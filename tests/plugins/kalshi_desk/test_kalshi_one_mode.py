"""One mode, Paper | Live (owner ruling 12/3): no second on/off switch for live orders.

Choosing Live is the owner's arming click (the same seal, human only, environment and caps from the click);
choosing Paper is the off, checked on the server. Live needs only a connected key for the configured environment;
missing caps keep the Send off with a sentence, not the mode. Served the way Hermes mounts the plugin, behind its
real session guard, with the in-memory keychain and a fake Kalshi transport.
"""
from __future__ import annotations

import json

import pytest

from tests.plugins.kalshi_desk.test_kalshi_connector import TICKER, created, write_config
from tests.plugins.kalshi_desk.test_kalshi_desk_routes import (  # noqa: F401  (pytest fixtures by name)
    ARM,
    GO_LIVE,
    NO_POSITION,
    PAPER,
    TICKET,
    _arm,
    _call,
    _config,
    _live_files,
    _save_key,
    _send_body,
    desk,
    no_network,
    token,
)

SEAL = ("kalshi_desk", "live", "seal.json")
CONNECT_FIRST = "Connect your Kalshi account first."
SET_CAPS_FIRST = "Set a per-order and a per-day dollar cap first."
NO_SEND_SCREEN = "This build cannot send a real order: it has no Send screen."


def _shot_modes(desk, token, monkeypatch):
    class FakePublic:
        def __init__(self, *args, **kwargs):
            pass

        def get_json(self, path, query=None, timeout=None):
            return {"markets": [], "events": []}

        def spot(self, timeout=None):
            return {"source": "test", "amount": "1"}
    monkeypatch.setattr(desk.module._part("desk"), "PublicClient", FakePublic)
    monkeypatch.setattr(desk.module, "public_client", lambda: FakePublic())
    shot = _call(desk.client, "get", "/snapshot", headers=token)
    assert shot.status_code == 200, shot.text
    return shot.json()


def test_live_is_refused_in_words_until_a_key_is_connected_and_paper_is_untouched(desk, token, monkeypatch):
    before = (_config(desk.root), _live_files(desk.root))
    refused = _call(desk.client, "post", "/mode", GO_LIVE, token)
    assert refused.status_code == 409
    assert refused.json()["detail"] == f"{CONNECT_FIRST} The desk stays on Paper."
    assert (_config(desk.root), _live_files(desk.root)) == before
    shot = _shot_modes(desk, token, monkeypatch)
    assert shot["mode"] == "paper"
    assert shot["modes"]["paper"] == {"available": True, "reason": None}
    assert (shot["modes"]["live"]["available"], shot["modes"]["live"]["reason"]) == (False, CONNECT_FIRST)


def test_with_a_key_live_is_available_and_names_what_a_click_must_echo(desk, token, monkeypatch):
    _save_key(desk, token)
    live = _shot_modes(desk, token, monkeypatch)["modes"]["live"]
    assert live == {"available": True, "reason": None, "environment": "production", "order_cap_usd": None,
                    "daily_cap_usd": None, "send_reason": NO_SEND_SCREEN, "caps_note": None}


def test_live_without_caps_reads_the_account_and_the_send_says_the_caps_come_first(desk, token):
    _save_key(desk, token)
    status = _call(desk.client, "post", "/mode", GO_LIVE, token).json()
    assert (status["mode"], status["armed"], status["send_ready"]) == ("live", False, False)
    assert (status["armed_reason"], status["send_reason"]) == (SET_CAPS_FIRST, NO_SEND_SCREEN)
    assert not desk.root.joinpath(*SEAL).exists()
    desk.answers((200, {"balance": 18792, "balance_dollars": "187.92", "portfolio_value_dollars": "0.00",
                        "updated_ts": 1}))
    balance = _call(desk.client, "get", "/live/balance", headers=token)
    assert balance.status_code == 200 and balance.json()["balance_cents"] == 18792
    desk.answers(NO_POSITION)
    prepare = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token)
    assert prepare.status_code == 410 and prepare.json()["detail"] == NO_SEND_SCREEN


def test_saving_caps_in_live_arms_and_choosing_paper_disarms_on_the_server(desk, token):
    """What a send would meet after Paper (live.py's gate) is held in test_kalshi_connector; here, the seal goes with
    the click on Paper and a config-only edit back to live does not bring it back."""
    status = _arm(desk, token)
    assert (status["mode"], status["armed"], status["send_ready"], status["send_reason"]) == (
        "live", True, False, NO_SEND_SCREEN)
    off = _call(desk.client, "post", "/mode", PAPER, token)
    assert off.status_code == 200 and off.json()["mode"] == "paper" and off.json()["armed"] is False
    assert not desk.root.joinpath(*SEAL).exists()
    write_config(desk.root, {"kalshi": {**_config(desk.root)["kalshi"], "mode": "live", "live_orders_enabled": True}})
    again = _call(desk.client, "get", "/live/status", headers=token).json()
    assert again["armed"] is False and "not sealed" in again["armed_reason"]
    transport = desk.answers(created())
    sent = _call(desk.client, "post", "/live/ticket/send", _send_body({"client_order_id": "desk-0123456789abcdef",
                                                                       "terms_digest": "0" * 64}), token)
    assert sent.status_code == 410 and transport.calls == []


def test_choosing_live_again_with_the_caps_the_desk_showed_arms_in_one_click(desk, token):
    _arm(desk, token)
    _call(desk.client, "post", "/mode", PAPER, token)
    live = _call(desk.client, "post", "/mode", {**GO_LIVE, "order_cap_usd": "5.00", "daily_cap_usd": "8.00"}, token)
    assert live.status_code == 200, live.text
    assert (live.json()["mode"], live.json()["armed"]) == ("live", True)
    assert desk.root.joinpath(*SEAL).exists()


# ---------------------------------------------------------------- one-click Live re-arms only caps the desk armed (A2)

CAPS_OUTSIDE = "The caps changed outside the desk. Save them in Account to arm."
RECORD = ("kalshi_desk", "live", "armed_caps.json")
BIG = {"order_cap_usd": "5000.00", "daily_cap_usd": "10000.00"}


def _config_caps(desk, order, daily):
    write_config(desk.root, {"kalshi": {**_config(desk.root).get("kalshi", {}), "live_order_cap_usd": order,
                                        "live_daily_cap_usd": daily}})


def _reads_only_with_the_sentence(desk, token, response, monkeypatch):
    assert response.status_code == 200, response.text
    status = response.json()
    assert (status["mode"], status["armed"], status["armed_reason"], status["caps_note"]) == (
        "live", False, CAPS_OUTSIDE, CAPS_OUTSIDE)
    assert not desk.root.joinpath(*SEAL).exists()
    assert _call(desk.client, "get", "/live/status", headers=token).json()["armed"] is False
    assert _shot_modes(desk, token, monkeypatch)["modes"]["live"]["caps_note"] == CAPS_OUTSIDE


def test_caps_raised_in_config_after_paper_are_not_armed_by_the_one_click_live(desk, token, monkeypatch):
    """Review r1 P2: armed at $5/$8, Paper, something writes $5,000/$10,000 into config, the Live click names them."""
    _arm(desk, token)
    _call(desk.client, "post", "/mode", PAPER, token)
    _config_caps(desk, 5000.00, 10000.00)
    live = _call(desk.client, "post", "/mode", {**GO_LIVE, **BIG}, token)
    _reads_only_with_the_sentence(desk, token, live, monkeypatch)
    assert _config(desk.root)["kalshi"]["live_orders_enabled"] is False


def test_a_fresh_desk_with_caps_placed_in_config_is_not_armed_by_the_live_click(desk, token, monkeypatch):
    _save_key(desk, token)
    _config_caps(desk, 5, 8)
    live = _call(desk.client, "post", "/mode", {**GO_LIVE, "order_cap_usd": "5.00", "daily_cap_usd": "8.00"}, token)
    _reads_only_with_the_sentence(desk, token, live, monkeypatch)
    assert not desk.root.joinpath(*RECORD).exists()
    armed = _call(desk.client, "post", "/live/arm", ARM, token)
    assert armed.status_code == 200 and armed.json()["armed"] is True and armed.json()["caps_note"] is None, \
        "saving the caps in Account arms"


def test_the_record_survives_paper_so_live_with_unchanged_caps_re_arms(desk, token):
    _arm(desk, token)
    assert desk.root.joinpath(*RECORD).exists()
    _call(desk.client, "post", "/mode", PAPER, token)
    assert desk.root.joinpath(*RECORD).exists() and not desk.root.joinpath(*SEAL).exists()
    live = _call(desk.client, "post", "/mode", {**GO_LIVE, "order_cap_usd": "5.00", "daily_cap_usd": "8.00"}, token)
    assert (live.json()["armed"], live.json()["caps_note"]) == (True, None)


@pytest.mark.parametrize("tamper", ["caps-edited", "damaged", "secret-gone"])
def test_a_tampered_record_is_no_record(desk, token, keychain, monkeypatch, tamper):
    _arm(desk, token)
    _call(desk.client, "post", "/mode", PAPER, token)
    path = desk.root.joinpath(*RECORD)
    shown = {"order_cap_usd": "5.00", "daily_cap_usd": "8.00"}
    if tamper == "caps-edited":
        record = json.loads(path.read_text(encoding="utf-8"))
        record.update(live_order_cap_cents=500000, live_daily_cap_cents=1000000)
        path.write_text(json.dumps(record), encoding="utf-8")
        _config_caps(desk, 5000.00, 10000.00)
        shown = BIG
    elif tamper == "damaged":
        path.write_text("{", encoding="utf-8")
    else:
        seal = desk.module._part("seal")
        keychain.entries = {key: value for key, value in keychain.entries.items() if key[0] != seal.CAPS_SERVICE}
    live = _call(desk.client, "post", "/mode", {**GO_LIVE, **shown}, token)
    _reads_only_with_the_sentence(desk, token, live, monkeypatch)


def test_the_demo_record_does_not_arm_production(desk, token, monkeypatch):
    _save_key(desk, token, "demo")
    assert _call(desk.client, "post", "/settings", {"setting": "kalshi.live_environment", "value": "demo"},
                 token).status_code == 200
    _call(desk.client, "post", "/mode", {**GO_LIVE, "environment": "demo"}, token)
    armed = _call(desk.client, "post", "/live/arm", {**ARM, "environment": "demo"}, token)
    assert armed.status_code == 200 and armed.json()["armed"] is True
    _call(desk.client, "post", "/mode", PAPER, token)
    assert _call(desk.client, "post", "/settings", {"setting": "kalshi.live_environment", "value": "production"},
                 token).status_code == 200
    _save_key(desk, token)
    live = _call(desk.client, "post", "/mode", {**GO_LIVE, "order_cap_usd": "5.00", "daily_cap_usd": "8.00"}, token)
    _reads_only_with_the_sentence(desk, token, live, monkeypatch)
    assert desk.root.joinpath("kalshi_desk", "demo", "armed_caps.json").exists()


def test_the_seal_itself_refuses_a_live_click_whose_caps_were_not_armed_here(desk, token):
    """The route chooses reads only; the seal holds the line too, inside its lock, for any other caller."""
    _save_key(desk, token)
    _config_caps(desk, 5, 8)
    seal = desk.module._part("seal")
    from hermes_cli.config import set_config_value
    with pytest.raises(desk.module._part("errors").KalshiError) as exc:
        seal.arm_from_desk(desk.root, set_config_value, 500, 800, live_click=True)
    assert exc.value.status == 409 and CAPS_OUTSIDE in str(exc.value)
    assert not desk.root.joinpath(*SEAL).exists() and _config(desk.root)["kalshi"].get("live_orders_enabled") is None


@pytest.mark.parametrize("shown", [
    {"order_cap_usd": None, "daily_cap_usd": None},
    {"order_cap_usd": "5.00", "daily_cap_usd": "80.00"},
], ids=["desk-drew-no-caps", "desk-drew-other-caps"])
def test_a_live_click_naming_other_caps_than_config_holds_now_is_refused(desk, token, shown):
    """The desk drew one set of caps; a config-only edit changed them before the click. Nothing arms."""
    _arm(desk, token)
    _call(desk.client, "post", "/mode", PAPER, token)
    before = (_config(desk.root), _live_files(desk.root))
    refused = _call(desk.client, "post", "/mode", {**GO_LIVE, **shown}, token)
    assert refused.status_code == 409 and "changed after the desk drew it" in refused.json()["detail"]
    assert (_config(desk.root), _live_files(desk.root)) == before


def test_a_live_click_for_one_environment_is_refused_when_config_names_the_other(desk, token):
    _save_key(desk, token)
    _save_key(desk, token, "demo")
    write_config(desk.root, {"kalshi": {"live_environment": "demo"}})
    before = (_config(desk.root), _live_files(desk.root))
    refused = _call(desk.client, "post", "/mode", GO_LIVE, token)
    assert refused.status_code == 409 and "demo" in refused.json()["detail"]
    assert (_config(desk.root), _live_files(desk.root)) == before


def test_caps_are_saved_only_in_live_mode(desk, token):
    _save_key(desk, token)
    refused = _call(desk.client, "post", "/live/arm", ARM, token)
    assert refused.status_code == 409 and "Paper mode" in refused.json()["detail"]
    assert "kalshi" not in _config(desk.root) and not desk.root.joinpath(*SEAL).exists()


def test_a_config_edit_to_paper_revokes_the_seal_at_the_next_read(desk, token):
    _arm(desk, token)
    write_config(desk.root, {"kalshi": {**_config(desk.root)["kalshi"], "mode": "paper"}})
    status = _call(desk.client, "get", "/live/status", headers=token).json()
    assert (status["mode"], status["armed"]) == ("paper", False)
    assert not desk.root.joinpath(*SEAL).exists()
    write_config(desk.root, {"kalshi": {**_config(desk.root)["kalshi"], "mode": "live"}})
    assert _call(desk.client, "get", "/live/status", headers=token).json()["armed"] is False


def test_paper_is_reachable_even_when_a_revoke_cannot_finish(desk, token, monkeypatch):
    _arm(desk, token)
    seal = desk.module._part("seal")
    monkeypatch.setattr(seal, "_revoke", lambda home, environment: (_ for _ in ()).throw(RuntimeError("boom")))
    off = _call(desk.client, "post", "/mode", PAPER, token)
    assert off.status_code == 500 and "RuntimeError" in off.json()["detail"] and "boom" not in off.json()["detail"]
    kalshi = _config(desk.root)["kalshi"]
    assert (kalshi["mode"], kalshi["live_orders_enabled"]) == ("paper", False)


@pytest.mark.parametrize("body", [
    {"mode": "live"}, {**GO_LIVE, "live_orders_enabled": True}, {"mode": "paper", "environment": "production"},
    {"mode": "off"}, {**GO_LIVE, "private_key": "x"},
], ids=["live-without-what-it-names", "extra-field", "paper-with-extra", "not-a-mode", "key-field"])
def test_a_mode_body_is_exact(desk, token, body):
    _save_key(desk, token)
    before = (_config(desk.root), _live_files(desk.root))
    response = _call(desk.client, "post", "/mode", body, token)
    assert response.status_code == 400, response.text
    assert (_config(desk.root), _live_files(desk.root)) == before


def test_15_each_desk_says_where_live_trading_is_in_its_own_words(desk, token, monkeypatch):
    """The owner's desk says what Live needs there; a bot's desk says which desk Live is on and which one this is,
    by the owner desk's display name once it has one."""
    assert _shot_modes(desk, token, monkeypatch)["modes"]["live"]["reason"] == CONNECT_FIRST
    monkeypatch.setenv("HERMES_HOME", str(desk.bot))
    here = desk.bot.name
    shot = _shot_modes(desk, token, monkeypatch)
    assert shot["owner"] == here
    assert shot["modes"]["live"] == {"available": False, "owner_desk": "the default profile", "here": here,
                                     "reason": f"Live trading is on the default profile's desk. You are on {here}'s."}
    (desk.root / "profile.yaml").write_text("display_name: Front Office\n", encoding="utf-8")
    named = _shot_modes(desk, token, monkeypatch)["modes"]["live"]
    assert (named["owner_desk"], named["reason"]) == ("Front Office", f"Live trading is on Front Office's desk. You are on {here}'s.")


def test_a_bot_desk_is_paper_only_and_never_reaches_the_owners_seal(desk, token, monkeypatch):
    _arm(desk, token)
    monkeypatch.setenv("HERMES_HOME", str(desk.bot))
    owner_before = (_config(desk.root), _live_files(desk.root))
    here = desk.bot.name
    live = _call(desk.client, "post", "/mode", GO_LIVE, token)
    assert (live.status_code, live.json()["detail"]) == (
        403, f"Live trading is on the default profile's desk. You are on {here}'s. The desk stays on paper.")
    paper = _call(desk.client, "post", "/mode", PAPER, token)
    assert paper.status_code == 200, paper.text
    assert (_config(desk.root), _live_files(desk.root)) == owner_before
    assert desk.state["transport"].calls == []
