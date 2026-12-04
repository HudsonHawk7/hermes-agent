"""Connecting the owner's Kalshi account from the desk (Part D, owner ruling 12/3): the desk makes the key pair on
this computer, answers only the public half, takes the Key ID Kalshi shows, and tests it with reads only. No route
accepts a private key: the old paste route refuses in words without reading its body.

``plugin_api.py`` is loaded by path exactly the way Hermes mounts it and served through FastAPI's TestClient behind
Hermes's real ``_require_token``; the keychain is the in-memory stand-in from conftest; every Kalshi request goes to
a fake transport, and the real opener is booby-trapped.
"""
from __future__ import annotations

import json
import logging

import pytest

from tests.plugins.kalshi_desk.test_kalshi_connector import created, write_config
from tests.plugins.kalshi_desk.test_kalshi_desk_routes import (  # noqa: F401  (pytest fixtures by name)
    ARM,
    GO_LIVE,
    NO_POSITION,
    PAPER,
    TICKET,
    _arm,
    _call,
    _config,
    _go_live,
    _live_files,
    _pem_lines,
    _save_key,
    desk,
    no_network,
    token,
)

SEAL = ("kalshi_desk", "live", "seal.json")
PROD = {"environment": "production"}
BALANCE = (200, {"balance": 18792, "portfolio_value": 0, "updated_ts": 1})


def _keys(key_id, scopes):
    return 200, {"api_keys": [{"api_key_id": key_id, "name": "desk", "scopes": scopes}]}


def _account(desk, token):
    status = _call(desk.client, "get", "/live/status", headers=token)
    assert status.status_code == 200, status.text
    return status.json()


def _no_key_text(desk, *texts):
    lines = _pem_lines(desk)
    for text in texts:
        assert desk.key_id not in text
        for line in lines:
            assert line not in text


# ---------------------------------------------------------------- the paste path is gone

@pytest.mark.parametrize("raw", [
    json.dumps({"api_key_id": "good-id",
                "private_key": "-----BEGIN PRIVATE KEY-----\nAAAAleaked\n-----END PRIVATE KEY-----"}),
    "-----BEGIN PRIVATE KEY-----AAAAleaked",
    "x" * 40000,
], ids=["json-key", "bare-pem", "oversize"])
def test_the_old_paste_route_refuses_in_one_sentence_and_reads_nothing(desk, token, keychain, caplog, raw):
    caplog.set_level(logging.DEBUG)
    response = desk.client.post("/api/plugins/kalshi_desk/live/key", content=raw.encode(),
                                headers={**token, "Content-Type": "application/json"})
    assert response.status_code == 410
    assert response.json()["detail"] == desk.module.PASTE_REFUSED
    assert response.json()["detail"] == ("This desk only uses a key it made itself. Create one in the Account widget "
                                         "and register its public key on Kalshi; a private key is never pasted in.")
    assert "AAAAleaked" not in response.text and "AAAAleaked" not in caplog.text
    assert keychain.entries == {} and _live_files(desk.root) == []


def test_the_paste_route_is_still_behind_the_session_guard(desk):
    response = _call(desk.client, "post", "/live/key", {"api_key_id": "x", "private_key": "AAAAleaked"})
    assert response.status_code == 401 and "AAAAleaked" not in response.text


@pytest.mark.parametrize("path,body", [
    ("/live/key/generate", {**PROD, "replace": False, "private_key": "AAAAleaked"}),
    ("/live/key/id", {**PROD, "api_key_id": "k", "private_key": "AAAAleaked"}),
    ("/live/key/test", {**PROD, "private_key": "AAAAleaked"}),
    ("/live/key/generate", {**PROD, "replace": False, "kalshi.private_key": "AAAAleaked"}),
    ("/live/key/generate", {**PROD, "replace": False, "KALSHI_PRIVATE_KEY": "AAAAleaked"}),
    ("/live/key/generate", {**PROD, "replace": False, "api_key_id": "k"}),
], ids=["generate", "id", "test", "config-name", "env-name", "id-on-generate"])
def test_no_account_route_takes_a_private_key(desk, token, keychain, path, body):
    response = _call(desk.client, "post", path, body, token)
    assert response.status_code == 400 and response.json()["detail"] == "key fields are not accepted on this desk"
    assert "AAAAleaked" not in response.text
    assert keychain.entries == {} and _live_files(desk.root) == []


def test_a_private_key_in_config_yaml_or_the_profile_env_is_never_a_key_source(desk, token, monkeypatch):
    write_config(desk.root, {"kalshi": {"api_key_id": desk.key_id, "private_key": "-----BEGIN PRIVATE KEY-----\n"
                                        "AAAAplanted\n-----END PRIVATE KEY-----\n"}})
    monkeypatch.setenv("KALSHI_PRIVATE_KEY", "-----BEGIN PRIVATE KEY-----\nAAAAenv\n-----END PRIVATE KEY-----\n")
    monkeypatch.setenv("KALSHI_API_KEY_ID", desk.key_id)
    status = _account(desk, token)
    assert status["account"]["state"] == "none" and status["key"] == {"production": "not set", "demo": "not set"}
    refused = _call(desk.client, "post", "/mode", GO_LIVE, token)
    assert refused.status_code == 409 and refused.json()["detail"] == (
        "Connect your Kalshi account first. The desk stays on Paper.")
    read = _call(desk.client, "get", "/live/balance", headers=token)
    assert read.status_code == 409 and desk.state["transport"].calls == []
    assert "AAAA" not in json.dumps(status) + refused.text + read.text


# ---------------------------------------------------------------- step 1: create a key on this computer

def test_generate_answers_only_the_public_key_and_never_logs_the_private_one(desk, token, caplog):
    caplog.set_level(logging.DEBUG)
    made = _call(desk.client, "post", "/live/key/generate", {**PROD, "replace": False}, token)
    assert made.status_code == 200, made.text
    answer = made.json()
    assert set(answer) == {"public_key_pem", "fingerprint", "key_type", "created_ts"}
    assert answer["key_type"] == "ed25519" and answer["public_key_pem"].startswith("-----BEGIN PUBLIC KEY-----")
    key = desk.module._part("keystore").KeyStore(desk.root).account()
    assert (key["state"], key["fingerprint"]) == ("key_made", answer["fingerprint"])
    pem = desk.module._part("keystore").KeyStore(desk.root)._payload()["private_key"]  # read here only to look for it
    for line in pem.splitlines()[1:-1]:
        assert line not in made.text and line not in caplog.text
    status = _account(desk, token)
    assert status["account"]["state"] == "key_made"
    assert status["account"]["public_key_pem"] == answer["public_key_pem"], "step 2 shows the same public key"
    for line in pem.splitlines()[1:-1]:
        assert line not in json.dumps(status)


def test_replacing_a_connected_key_needs_replace_and_revokes_the_seal_first(desk, token):
    _arm(desk, token)
    assert _account(desk, token)["armed"] is True
    again = _call(desk.client, "post", "/live/key/generate", {**PROD, "replace": False}, token)
    assert again.status_code == 409 and "confirm to replace it" in again.json()["detail"]
    assert _account(desk, token)["armed"] is True, "a refused replace changes nothing"
    bad_id = _call(desk.client, "post", "/live/key/id", {**PROD, "api_key_id": "not a key id"}, token)
    assert bad_id.status_code == 400 and _account(desk, token)["armed"] is True, "nor does a refused Key ID"
    replaced = _call(desk.client, "post", "/live/key/generate", {**PROD, "replace": True}, token)
    assert replaced.status_code == 200, replaced.text
    assert not desk.root.joinpath(*SEAL).exists()
    status = _account(desk, token)
    assert (status["armed"], status["send_ready"], status["account"]["state"]) == (False, False, "key_made")
    assert status["armed_reason"] == "Connect your Kalshi account first."
    desk.answers(NO_POSITION)
    refused = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token)
    assert refused.status_code == 410 and desk.state["transport"].calls == []


@pytest.mark.parametrize("body", [{"environment": "staging", "replace": False}, {**PROD, "replace": "yes"},
                                  {**PROD}], ids=["unknown-environment", "replace-not-bool", "no-replace"])
def test_a_generate_body_is_exact(desk, token, keychain, body):
    response = _call(desk.client, "post", "/live/key/generate", body, token)
    assert response.status_code == 400, response.text
    assert keychain.entries == {} and _live_files(desk.root) == []


# ---------------------------------------------------------------- step 3: the Key ID, then the test

def test_the_key_id_needs_a_key_made_here_and_is_never_echoed(desk, token):
    first = _call(desk.client, "post", "/live/key/id", {**PROD, "api_key_id": desk.key_id}, token)
    assert first.status_code == 409 and first.json()["detail"] == "Create a key on this computer first (step 1)."
    _call(desk.client, "post", "/live/key/generate", {**PROD, "replace": False}, token)
    bad = _call(desk.client, "post", "/live/key/id", {**PROD, "api_key_id": "not a key id"}, token)
    assert bad.status_code == 400 and "not a key id" not in bad.json()["detail"]
    saved = _call(desk.client, "post", "/live/key/id", {**PROD, "api_key_id": desk.key_id}, token)
    assert saved.status_code == 200, saved.text
    assert saved.json()["account"]["state"] == "connected" and desk.key_id not in saved.text


def test_save_and_test_connects_with_reads_only_and_says_the_cash(desk, token, caplog):
    caplog.set_level(logging.DEBUG)
    _save_key(desk, token)
    transport = desk.answers(BALANCE, _keys(desk.key_id, ["read", "write"]))
    tested = _call(desk.client, "post", "/live/key/test", PROD, token)
    assert tested.status_code == 200, tested.text
    answer = tested.json()
    assert (answer["ok"], answer["message"]) == (True, "Connected. Cash $187.92.")
    account = answer["account"]
    assert (account["state"], account["can_trade"], account["scopes_text"]) == ("connected", True,
                                                                                 "Can read and trade.")
    assert account["test_message"] == "Connected. Cash $187.92." and account["tested_ts"]
    assert [call["method"] for call in transport.calls] == ["GET", "GET"]
    assert [call["url"].rsplit("/trade-api/v2", 1)[1] for call in transport.calls] == ["/portfolio/balance",
                                                                                       "/api_keys"]
    assert not [name for name in _live_files(desk.root) if name.endswith(("orders.jsonl", "confirms.json"))], (
        "no journal, no confirm: a test orders nothing")
    _no_key_text(desk, tested.text, caplog.text)


def test_a_read_only_key_keeps_live_mode_but_the_send_says_so(desk, token):
    _save_key(desk, token)
    desk.answers(BALANCE, _keys(desk.key_id, ["read"]))
    tested = _call(desk.client, "post", "/live/key/test", PROD, token).json()
    assert tested["account"]["scopes_text"] == "Can read your account. Cannot place orders."
    live = _call(desk.client, "post", "/mode", {**GO_LIVE, "order_cap_usd": None, "daily_cap_usd": None}, token)
    assert live.status_code == 200 and live.json()["mode"] == "live"
    armed = _call(desk.client, "post", "/live/arm", ARM, token)
    assert armed.status_code == 200, armed.text
    status = armed.json()
    assert (status["armed"], status["send_ready"], status["armed_reason"]) == (False, False, "This key is read-only.")
    # the send gate's own read-only refusal is held in test_kalshi_connector; the route refuses before it here
    desk.answers(NO_POSITION)
    prepare = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token)
    assert prepare.status_code == 410 and desk.state["transport"].calls == []


@pytest.mark.parametrize("answers,message", [
    (((404, {"error": {"code": "not_found"}}),),
     "Kalshi production does not know this Key ID. A key registered on Kalshi demo works only there; register the "
     "public key on Kalshi production, or switch the desk to demo."),
    (((403, {"error": {"code": "forbidden"}}),),
     "Kalshi production says this key may not read your balance. Give the key read access on Kalshi's API keys "
     "page, then test again."),
    ((TimeoutError("timed out"),), "Kalshi production did not answer within 10 seconds. Nothing changed; test again."),
], ids=["wrong-environment", "no-read-scope", "timeout"])
def test_a_failed_test_answers_in_its_sentence_and_is_kept(desk, token, answers, message):
    _save_key(desk, token)
    desk.answers(*answers)
    tested = _call(desk.client, "post", "/live/key/test", PROD, token)
    assert tested.status_code == 200, tested.text
    assert (tested.json()["ok"], tested.json()["message"]) == (False, message)
    account = _account(desk, token)["account"]
    assert (account["test_ok"], account["test_message"], account["state"]) == (False, message, "connected")


def test_testing_before_the_key_id_says_what_comes_first(desk, token):
    no_key = _call(desk.client, "post", "/live/key/test", PROD, token)
    assert no_key.status_code == 409 and no_key.json()["detail"] == "Connect your Kalshi account first."
    _call(desk.client, "post", "/live/key/generate", {**PROD, "replace": False}, token)
    no_id = _call(desk.client, "post", "/live/key/test", PROD, token)
    assert no_id.status_code == 409 and no_id.json()["detail"] == "Paste the Key ID Kalshi shows you first."
    assert desk.state["transport"].calls == []


# ---------------------------------------------------------------- Disconnect

def test_disconnect_removes_the_key_and_the_seal(desk, token, keychain):
    _arm(desk, token)
    gone = _call(desk.client, "post", "/live/key/clear", PROD, token)
    assert gone.status_code == 200, gone.text
    assert gone.json()["account"]["state"] == "none"
    assert not desk.root.joinpath(*SEAL).exists()
    assert not desk.root.joinpath("kalshi_desk", "live", "credentials.json").exists()
    status = _account(desk, token)
    assert (status["mode"], status["armed"], status["armed_reason"]) == ("live", False,
                                                                         "Connect your Kalshi account first.")
    transport = desk.answers(created())
    read = _call(desk.client, "get", "/live/balance", headers=token)
    assert read.status_code == 409 and transport.calls == []
    paper = _call(desk.client, "post", "/mode", PAPER, token)
    assert paper.status_code == 200, "Paper is always reachable"


def test_a_key_change_waits_for_an_arm_in_progress_and_then_revokes_it(desk, token, monkeypatch):
    """The arm holds the seal lock from its check of the key to its seal; a key change takes the same lock, so it
    lands after the seal and removes it."""
    import threading
    _save_key(desk, token)
    _go_live(desk, token)
    seal = desk.module._part("seal")
    real_seal = seal._seal
    sealing, release = threading.Event(), threading.Event()

    def slow_seal(*args):
        sealing.set()
        release.wait(10)
        return real_seal(*args)
    monkeypatch.setattr(seal, "_seal", slow_seal)
    results = {}
    arm = threading.Thread(target=lambda: results.setdefault(
        "arm", _call(desk.client, "post", "/live/arm", ARM, token).status_code))
    arm.start()
    assert sealing.wait(10)
    clear = threading.Thread(target=lambda: results.setdefault(
        "clear", _call(desk.client, "post", "/live/key/clear", PROD, token).status_code))
    clear.start()
    clear.join(0.5)
    assert clear.is_alive(), "the Disconnect waits for the arm's lock"
    release.set()
    arm.join(10)
    clear.join(10)
    assert results == {"arm": 200, "clear": 200}
    assert not desk.root.joinpath(*SEAL).exists()
    assert _account(desk, token)["armed"] is False


# ---------------------------------------------------------------- who may call

@pytest.mark.parametrize("path,body", [
    ("/live/key/generate", {**PROD, "replace": True}),
    ("/live/key/id", {**PROD, "api_key_id": "a952bcbe-ec3b-4b5b-b8f9-11dae589608c"}),
    ("/live/key/test", PROD),
    ("/live/key/clear", PROD),
], ids=["generate", "id", "test", "clear"])
def test_a_bot_desk_and_a_caller_without_the_session_cannot_touch_the_owners_key(desk, token, monkeypatch, path,
                                                                                  body):
    _save_key(desk, token)
    owner_before = (_config(desk.root), _live_files(desk.root),
                    desk.module._part("keystore").KeyStore(desk.root).account())
    assert _call(desk.client, "post", path, body).status_code == 401
    monkeypatch.setenv("HERMES_HOME", str(desk.bot))
    refused = _call(desk.client, "post", path, body, token)
    assert refused.status_code == 403 and "owner's own desk" in refused.json()["detail"]
    monkeypatch.setenv("HERMES_HOME", str(desk.root))
    assert (_config(desk.root), _live_files(desk.root),
            desk.module._part("keystore").KeyStore(desk.root).account()) == owner_before
    assert desk.state["transport"].calls == []


def test_the_owner_snapshot_shows_key_presence_and_a_bot_snapshot_does_not(desk, token, monkeypatch):
    class FakePublic:
        def __init__(self, *args, **kwargs):
            pass

        def get_json(self, path, query=None, timeout=None):
            return {"markets": [], "events": []}

        def spot(self, timeout=None):
            return {"source": "test", "amount": "1"}
    monkeypatch.setattr(desk.module._part("desk"), "PublicClient", FakePublic)
    monkeypatch.setattr(desk.module, "public_client", lambda: FakePublic())
    _save_key(desk, token)
    owner_shot = _call(desk.client, "get", "/snapshot", headers=token)
    assert owner_shot.status_code == 200, owner_shot.text
    assert owner_shot.json()["ticket"]["api_key_id"] == "set"
    assert owner_shot.json()["modes"]["live"]["available"] is True
    monkeypatch.setenv("HERMES_HOME", str(desk.bot))
    bot_shot = _call(desk.client, "get", "/snapshot", headers=token)
    assert bot_shot.status_code == 200, bot_shot.text
    assert bot_shot.json()["ticket"]["api_key_id"] == desk.module._part("desk").KEY_NOT_SHOWN
    _no_key_text(desk, owner_shot.text, bot_shot.text)
