"""The owner's live desk and settings routes, served the way Hermes mounts them.

``plugin_api.py`` is loaded by path (``spec_from_file_location``) and served through FastAPI's TestClient behind
Hermes's real ``hermes_cli.web_server._require_token``. The keychain is the in-memory stand-in from conftest; every
Kalshi request goes to a fake transport, and the real opener is booby-trapped so nothing can leave the process.

The card's SAFETY line, held here: only a person's click in the desk turns live orders on or confirms an order. A
caller without the dashboard session (an agent, a bot, a script) gets 401 on every route; a request served for a
bot's profile gets 403; neither writes config, seals, journals or sends.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import sys
import threading
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.plugins.kalshi_desk.test_kalshi_connector import TICKER, FakeTransport, created, write_config

API_FILE = Path(__file__).resolve().parents[3] / "plugins" / "kalshi_desk" / "dashboard" / "plugin_api.py"
PREFIX = "/api/plugins/kalshi_desk"
NO_POSITION = (200, {"market_positions": [], "event_positions": [], "cursor": ""})
ARM = {"order_cap_usd": "5.00", "daily_cap_usd": "8.00", "environment": "production"}
TICKET = {"ticker": TICKER, "side": "yes", "price_cents": 56, "count": 3, "environment": "production"}
DIGEST = "0" * 64

GO_LIVE = {"mode": "live", "environment": "production", "order_cap_usd": None, "daily_cap_usd": None}
PAPER = {"mode": "paper"}

ROUTES = [
    ("get", "/live/status", None),
    ("post", "/live/arm", ARM),
    ("get", "/live/balance", None),
    ("get", "/live/orders", None),
    ("get", "/live/fills", None),
    ("get", "/live/positions", None),
    ("post", "/live/ticket/prepare", TICKET),
    ("post", "/live/ticket/send", {"client_order_id": "desk-0123456789abcdef", "terms_digest": DIGEST}),
    ("post", "/live/orders/cancel", {"order_id": "ord-1", "ticker": TICKER, "environment": "production"}),
    ("post", "/live/orders/reconcile", {"client_order_id": "desk-0123456789abcdef", "environment": "production"}),
    ("get", "/settings", None),
    ("post", "/settings", {"setting": "kalshi.poll_seconds", "value": 5}),
    ("post", "/live/key/generate", {"environment": "production", "replace": True}),
    ("post", "/live/key/id", {"environment": "production", "api_key_id": "a952bcbe-ec3b-4b5b-b8f9-11dae589608c"}),
    ("post", "/live/key/test", {"environment": "production"}),
    ("post", "/live/key/clear", {"environment": "production"}),
]
KEY_WRITES = ("/live/key/generate", "/live/key/id", "/live/key/test", "/live/key/clear")
ROUTE_IDS = [f"{method} {path}" for method, path, _body in ROUTES]
# the mode control is behind the same session guard; on a bot's desk it is paper only, so it is not in ROUTES' 403
GUARDED = ROUTES + [("post", "/mode", GO_LIVE), ("post", "/mode", PAPER)]
GUARDED_IDS = ROUTE_IDS + ["post /mode live", "post /mode paper"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any request that reaches the real opener fails the test instead of leaving the process."""
    import urllib.request

    def refuse(*_args, **_kwargs):
        raise AssertionError("a test reached the real network")
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)


def _load():
    for name in [n for n in sys.modules if n.startswith("hermes_plugins_kalshi_desk_api")]:
        sys.modules.pop(name)
    spec = importlib.util.spec_from_file_location("kalshi_desk_plugin_api_routes_under_test", API_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _app(module, scope_home=None):
    app = FastAPI()
    if scope_home is not None:
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override

        @app.middleware("http")
        async def profile_scope(request, call_next):  # what the dashboard does for a profile-scoped request
            token = set_hermes_home_override(str(scope_home))
            try:
                return await call_next(request)
            finally:
                reset_hermes_home_override(token)
    app.include_router(module.router, prefix=PREFIX)
    return TestClient(app)


@pytest.fixture
def desk(homes, keychain, monkeypatch, key_id):
    root, bot = homes
    module = _load()
    state = {"transport": FakeTransport()}
    live = module._part("live")
    monkeypatch.setattr(live, "urllib_transport", lambda *args: state["transport"](*args))

    def answers(*queued):
        state["transport"] = FakeTransport(*queued)
        return state["transport"]
    desk_api = type("Desk", (), {})()
    desk_api.module, desk_api.client, desk_api.root, desk_api.bot = module, _app(module), root, bot
    desk_api.answers, desk_api.state = answers, state
    desk_api.key_id, desk_api.pems = key_id, []
    return desk_api


@pytest.fixture
def token():
    from hermes_cli import web_server
    return {web_server._SESSION_HEADER_NAME: web_server._SESSION_TOKEN}


def _call(client, method, path, body=None, headers=None, params=None):
    kwargs = {"headers": headers or {}}
    if params:
        kwargs["params"] = params
    if method == "post":
        kwargs["json"] = body if body is not None else {}
    return getattr(client, method)(PREFIX + path, **kwargs)


def _config(root):
    import hermes_yaml
    return hermes_yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8")) or {}


def _save_key(desk, token, environment=None):
    """Connect through the desk's own routes: it makes the key pair, then takes the Key ID. Keeps the private key's
    PEM lines (read back from the key store) so tests can prove no answer or log line carries them."""
    environment = environment or "production"
    made = _call(desk.client, "post", "/live/key/generate", {"environment": environment, "replace": True}, token)
    assert made.status_code == 200, made.text
    saved = _call(desk.client, "post", "/live/key/id", {"environment": environment, "api_key_id": desk.key_id},
                  token)
    assert saved.status_code == 200, saved.text
    key = desk.module._part("keystore").KeyStore(desk.root, environment).credentials().key
    desk.pems.append(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()).decode("ascii"))
    return made.json()


def _pem_lines(desk):
    assert desk.pems, "no key was made, so there is nothing to look for"
    return [line for pem in desk.pems for line in pem.splitlines()[1:-1]]


def _send_body(confirm):
    return {"client_order_id": confirm["client_order_id"], "terms_digest": confirm["terms_digest"]}


def _go_live(desk, token):
    live = _call(desk.client, "post", "/mode", GO_LIVE, token)
    assert live.status_code == 200, live.text
    return live.json()


def _arm(desk, token):
    """The owner's flow: connect, choose Live (no caps yet), save both caps."""
    _save_key(desk, token)
    _go_live(desk, token)
    armed = _call(desk.client, "post", "/live/arm", ARM, token)
    assert armed.status_code == 200, armed.text
    return armed.json()


def _no_secret(desk, *responses):
    for response in responses:
        text = response.text
        assert desk.key_id not in text
        for line in _pem_lines(desk):
            assert line not in text


def _live_files(root):
    folder = root / "kalshi_desk"
    return sorted(p.relative_to(root).as_posix() for p in folder.rglob("*") if p.is_file()) if folder.exists() else []


# ---------------------------------------------------------------- who may call

@pytest.mark.parametrize("method,path,body", GUARDED, ids=GUARDED_IDS)
@pytest.mark.parametrize("headers", [{}, "wrong"], ids=["no-session", "wrong-token"])
def test_without_the_dashboard_session_every_route_is_401_and_touches_nothing(desk, method, path, body, headers):
    """What an agent, a bot's tool or a script on this machine has: the route, no dashboard session."""
    from hermes_cli import web_server
    if headers == "wrong":
        headers = {web_server._SESSION_HEADER_NAME: "not-the-session-token"}
    before = (_config(desk.root), _live_files(desk.root))
    response = _call(desk.client, method, path, body, headers)
    assert response.status_code == 401, response.text
    assert (_config(desk.root), _live_files(desk.root)) == before
    assert desk.state["transport"].calls == []


def test_an_agent_without_the_session_cannot_confirm_an_order_the_owner_prepared(desk, token):
    _arm(desk, token)
    desk.answers(NO_POSITION)
    confirm = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token).json()
    transport = desk.answers(created())
    for path, body in (("/live/ticket/send", _send_body(confirm)),
                       ("/live/arm", {**ARM, "order_cap_usd": "500.00", "daily_cap_usd": "800.00"}),
                       ("/mode", {**GO_LIVE, "order_cap_usd": "500.00", "daily_cap_usd": "800.00"}),
                       ("/mode", PAPER)):
        assert _call(desk.client, "post", path, body).status_code == 401
    assert transport.calls == []
    assert _config(desk.root)["kalshi"]["live_order_cap_usd"] == 5
    assert _call(desk.client, "get", "/live/status", headers=token).json()["armed"] is True


@pytest.mark.parametrize("method,path,body", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize("scoped_by", ["environment", "contextvar"])
def test_a_bot_profile_desk_gets_403_on_every_route(desk, token, monkeypatch, method, path, body, scoped_by):
    _arm(desk, token)
    client = desk.client
    if scoped_by == "environment":
        monkeypatch.setenv("HERMES_HOME", str(desk.bot))
    else:
        client = _app(desk.module, scope_home=desk.bot)
    before = (_config(desk.root), _config(desk.bot), _live_files(desk.root), _live_files(desk.bot))
    response = _call(client, method, path, body, token)
    assert response.status_code == 403, response.text
    assert "owner's own desk" in response.json()["detail"]
    assert (_config(desk.root), _config(desk.bot), _live_files(desk.root), _live_files(desk.bot)) == before
    assert desk.state["transport"].calls == []


def test_the_work_runs_on_a_worker_thread_with_the_requests_profile(desk, token, monkeypatch):
    seen = {}
    real_home = desk.module.profile_home
    live_desk = desk.module._part("live_desk")
    real_status = live_desk.status

    def home_on_loop():
        seen["route"] = threading.get_ident()
        return real_home()

    def status_on_worker(home, read_config, writer):
        from hermes_constants import get_hermes_home
        seen["work"], seen["home"] = threading.get_ident(), get_hermes_home()
        return real_status(home, read_config, writer)
    monkeypatch.setattr(desk.module, "profile_home", home_on_loop)
    monkeypatch.setattr(live_desk, "status", status_on_worker)
    assert _call(desk.client, "get", "/live/status", headers=token).status_code == 200
    assert seen["route"] != seen["work"]
    assert Path(seen["home"]).resolve() == desk.root.resolve()


# ---------------------------------------------------------------- the live switch

def test_arm_writes_config_then_seals_and_off_revokes(desk, token):
    status = _arm(desk, token)
    assert status["armed"] is True and status["armed_reason"] is None
    assert (status["environment"], status["order_cap_cents"], status["daily_cap_cents"]) == ("production", 500, 800)
    assert (status["spent_today_cents"], status["remaining_today_cents"]) == (0, 800)
    assert status["key"] == {"production": "set", "demo": "not set"}
    kalshi = _config(desk.root)["kalshi"]
    assert (kalshi["mode"], kalshi["live_orders_enabled"], kalshi["live_order_cap_usd"],
            kalshi["live_daily_cap_usd"]) == ("live", True, 5, 8)
    assert (desk.root / "kalshi_desk" / "live" / "seal.json").exists()
    off = _call(desk.client, "post", "/mode", PAPER, token)
    assert off.status_code == 200, off.text
    assert (off.json()["mode"], off.json()["armed"], off.json()["live_orders_enabled"]) == ("paper", False, False)
    assert (_config(desk.root)["kalshi"]["mode"], _config(desk.root)["kalshi"]["live_orders_enabled"]) == (
        "paper", False)
    assert not (desk.root / "kalshi_desk" / "live" / "seal.json").exists()


def test_there_is_no_separate_live_off_route(desk, token):
    """Paper is the off; a second off would be a second switch for one either/or choice."""
    _arm(desk, token)
    response = _call(desk.client, "post", "/live/disarm", {}, token)
    assert response.status_code in (404, 405)
    assert (desk.root / "kalshi_desk" / "live" / "seal.json").exists()


def test_status_says_why_it_is_not_armed(desk, token):
    first = _call(desk.client, "get", "/live/status", headers=token).json()
    assert first["armed"] is False and first["armed_reason"] == "The desk is in Paper mode. Paper sends nothing."
    assert first["send_reason"] == first["armed_reason"] and first["key"]["production"] == "not set"
    _arm(desk, token)
    write_config(desk.root, {"kalshi": {**_config(desk.root)["kalshi"], "live_order_cap_usd": 50}})
    raised = _call(desk.client, "get", "/live/status", headers=token).json()
    assert raised["armed"] is False and "Live orders are OFF" in raised["armed_reason"]
    assert not (desk.root / "kalshi_desk" / "live" / "seal.json").exists()  # the read revoked the seal


@pytest.mark.parametrize("body", [
    {**ARM, "order_cap_usd": "5.001"}, {**ARM, "order_cap_usd": "0"}, {**ARM, "environment": "staging"},
    {**ARM, "order_cap_usd": None}, {**ARM, "order_cap_usd": True}, {**ARM, "environment": None},
    {"order_cap_usd": "5.00", "daily_cap_usd": "8.00"}, {**ARM, "live_orders_enabled": True},
])
def test_arm_refuses_inexact_or_missing_caps_and_writes_nothing(desk, token, body):
    _save_key(desk, token)
    response = _call(desk.client, "post", "/live/arm", body, token)
    assert response.status_code == 400, response.text
    assert "kalshi" not in _config(desk.root)
    assert not (desk.root / "kalshi_desk" / "live" / "seal.json").exists()


def test_arm_without_a_key_is_refused(desk, token):
    response = _call(desk.client, "post", "/live/arm", ARM, token)
    assert response.status_code == 409 and "key" in response.json()["detail"]
    assert "kalshi" not in _config(desk.root)


# ---------------------------------------------------------------- the ticket

def test_prepare_answers_what_the_confirm_must_show_and_send_sends_it_once(desk, token):
    _arm(desk, token)
    desk.answers(NO_POSITION)
    prepared = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token)
    assert prepared.status_code == 200, prepared.text
    confirm = prepared.json()
    assert set(confirm) == {"client_order_id", "ticker", "side", "price_cents", "count", "environment",
                            "prepared_at", "expires_at", "action", "contract_cents", "fee_cents", "total_cents",
                            "order_cap_cents", "daily_cap_cents", "spent_today_cents", "remaining_today_cents",
                            "remaining_after_cents", "netting", "warnings", "counted", "fee_basis", "terms_digest"}
    assert (confirm["contract_cents"], confirm["fee_cents"], confirm["total_cents"]) == (168, 6, 174)
    assert (confirm["remaining_today_cents"], confirm["remaining_after_cents"]) == (800, 626)
    transport = desk.answers(created(client_order_id=confirm["client_order_id"]))
    sent = _call(desk.client, "post", "/live/ticket/send", _send_body(confirm), token)
    assert sent.status_code == 200, sent.text
    assert sent.json()["state"] == "accepted" and sent.json()["order_id"] == "ord-1"
    (post,) = transport.posts()
    assert json.loads(post["body"])["client_order_id"] == confirm["client_order_id"]
    again = _call(desk.client, "post", "/live/ticket/send", _send_body(confirm), token)
    assert again.status_code == 409 and len(transport.posts()) == 1
    _no_secret(desk, prepared, sent, again)


def test_a_no_buy_against_held_yes_carries_the_netting_warning(desk, token):
    _arm(desk, token)
    desk.answers((200, {"market_positions": [{"ticker": TICKER, "position_fp": "5.00", "netting_enabled": True}],
                        "event_positions": [], "cursor": ""}))
    confirm = _call(desk.client, "post", "/live/ticket/prepare", {**TICKET, "side": "no", "price_cents": 40},
                    token).json()
    assert confirm["netting"]["nets_against_held"] is True
    (warning,) = confirm["warnings"]
    assert "NO buy" in warning and "5 YES" in warning


def test_prepare_with_live_orders_off_is_403_and_sends_nothing(desk, token):
    _save_key(desk, token)
    response = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token)
    assert response.status_code == 403
    assert desk.state["transport"].calls == []


@pytest.mark.parametrize("body", [
    {"ticker": TICKER, "side": "yes", "price_cents": 56}, {**TICKET, "client_order_id": "mine-1"},
    {**TICKET, "private_key": "AAAAleaked"},
])
def test_a_ticket_body_is_exact_and_never_echoed(desk, token, body):
    _arm(desk, token)
    response = _call(desk.client, "post", "/live/ticket/prepare", body, token)
    assert response.status_code == 400 and "AAAAleaked" not in response.text
    assert desk.state["transport"].calls == []


def test_an_unknown_send_is_listed_and_reconcile_finds_it(desk, token):
    _arm(desk, token)
    desk.answers(NO_POSITION)
    confirm = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token).json()
    cid = confirm["client_order_id"]
    desk.answers(TimeoutError("timed out"))
    assert _call(desk.client, "post", "/live/ticket/send", _send_body(confirm), token).json()["state"] == "unknown"
    status = _call(desk.client, "get", "/live/status", headers=token).json()
    assert [row["client_order_id"] for row in status["unresolved_orders"]] == [cid]
    assert status["spent_today_cents"] == 174
    desk.answers((200, {"orders": [{"order_id": "ord-9", "client_order_id": cid, "status": "resting"}],
                        "cursor": ""}))
    found = _call(desk.client, "post", "/live/orders/reconcile", {"client_order_id": cid, "environment": "production"},
                  token)
    assert found.status_code == 200, found.text
    assert found.json()["state"] == "accepted" and found.json()["order_id"] == "ord-9"
    assert _call(desk.client, "get", "/live/status", headers=token).json()["unresolved_orders"] == []
    assert desk.state["transport"].posts() == []


def test_cancel_sends_one_delete_and_says_what_kalshi_said(desk, token):
    _save_key(desk, token)
    transport = desk.answers((200, {"order_id": "ord-1", "reduced_by": "3.00"}))
    response = _call(desk.client, "post", "/live/orders/cancel",
                     {"order_id": "ord-1", "ticker": TICKER, "environment": "production"}, token)
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "canceled"
    (call,) = transport.calls
    assert call["method"] == "DELETE" and "/portfolio/events/orders/ord-1?market_ticker=" in call["url"]


# ---------------------------------------------------------------- account reads

def test_balance_orders_fills_and_positions_are_signed_reads_with_the_environment(desk, token):
    _save_key(desk, token)
    desk.answers((200, {"balance": 1234, "balance_dollars": "12.34", "portfolio_value_dollars": "1.00",
                        "updated_ts": 1}))
    balance = _call(desk.client, "get", "/live/balance", headers=token)
    assert balance.json() == {"environment": "production", "balance_cents": 1234, "balance_dollars": "12.34",
                              "portfolio_value_dollars": "1.00", "updated_ts": 1}
    desk.answers((200, {"orders": [{"order_id": "ord-1"}], "cursor": ""}))
    assert _call(desk.client, "get", "/live/orders", headers=token).json() == {
        "environment": "production", "orders": [{"order_id": "ord-1"}], "complete": True}
    desk.answers((200, {"fills": [{"fill_id": "f-1"}], "cursor": "c2"}))
    assert _call(desk.client, "get", "/live/fills", headers=token, params={"limit": 5}).json() == {
        "environment": "production", "fills": [{"fill_id": "f-1"}], "cursor": "c2"}
    transport = desk.answers(NO_POSITION)
    assert _call(desk.client, "get", "/live/positions", headers=token).json() == {
        "environment": "production", "market_positions": [], "complete": True}
    assert transport.calls[0]["method"] == "GET" and "KALSHI-ACCESS-SIGNATURE" in transport.calls[0]["headers"]
    _no_secret(desk, balance)


def test_a_read_without_a_key_is_refused_in_words(desk, token):
    response = _call(desk.client, "get", "/live/balance", headers=token)
    assert response.status_code == 409
    assert response.json()["detail"] == "Connect your Kalshi account first: no key is saved on this desk."


# ---------------------------------------------------------------- demo vs production keys

def test_the_key_routes_keep_the_demo_key_apart(desk, token):
    _save_key(desk, token, "demo")
    assert _call(desk.client, "get", "/live/key", headers=token).json()["private_key"] == "not set"
    assert _call(desk.client, "get", "/live/key", headers=token,
                 params={"environment": "demo"}).json()["private_key"] == "set"
    bad = _call(desk.client, "get", "/live/key", headers=token, params={"environment": "https://evil.example"})
    assert bad.status_code == 400
    status = _call(desk.client, "get", "/live/status", headers=token).json()
    assert status["key"] == {"production": "not set", "demo": "set"}


def test_switching_to_demo_sends_reads_to_the_demo_host_with_the_demo_key(desk, token):
    _save_key(desk, token, "demo")
    switched = _call(desk.client, "post", "/settings", {"setting": "kalshi.live_environment", "value": "demo"}, token)
    assert switched.status_code == 200, switched.text
    transport = desk.answers((200, {"balance": 1, "balance_dollars": "0.01", "updated_ts": 1}))
    assert _call(desk.client, "get", "/live/balance", headers=token).json()["environment"] == "demo"
    assert transport.calls[0]["url"].startswith("https://external-api.demo.kalshi.co/trade-api/v2/")


def test_the_environment_cannot_switch_while_armed(desk, token):
    _arm(desk, token)
    response = _call(desk.client, "post", "/settings", {"setting": "kalshi.live_environment", "value": "demo"},
                     token)
    assert response.status_code == 409
    assert "live_environment" not in _config(desk.root)["kalshi"]


# ---------------------------------------------------------------- settings

def test_the_settings_routes_show_and_write_the_card_settings(desk, token):
    shown = _call(desk.client, "get", "/settings", headers=token)
    assert shown.status_code == 200, shown.text
    names = [row["setting"] for row in shown.json()["settings"]]
    assert names[0] == "kalshi.live_orders_enabled" and "kalshi.opening_live_armed" in names
    written = _call(desk.client, "post", "/settings", {"setting": "kalshi.poll_seconds", "value": 5}, token)
    assert written.status_code == 200, written.text
    assert written.json()["written"] == {"setting": "kalshi.poll_seconds", "null": False}
    assert _config(desk.root)["kalshi"]["poll_seconds"] == 5
    for setting, status in (("kalshi.opening_live_armed", 403), ("kalshi.live_orders_enabled", 409),
                            ("kalshi.live_order_cap_usd", 409), ("kalshi.private_key", 409)):
        refused = _call(desk.client, "post", "/settings", {"setting": setting, "value": "true"}, token)
        assert refused.status_code == status, (setting, refused.text)
    assert _config(desk.root)["kalshi"] == {"poll_seconds": 5}


def test_no_answer_or_log_line_carries_the_key(desk, token, caplog):
    caplog.set_level(logging.DEBUG)
    _arm(desk, token)
    responses = [_call(desk.client, method, path, body, token) for method, path, body in ROUTES
                 if path not in ("/live/arm", "/live/ticket/send", "/live/orders/cancel", "/live/balance",
                                 "/live/orders", "/live/fills", "/live/positions", "/live/ticket/prepare",
                                 *KEY_WRITES)]
    _no_secret(desk, *responses)
    assert desk.key_id not in caplog.text
    for line in _pem_lines(desk):
        assert line not in caplog.text


# ---------------------------------------------------------------- the click names what the person saw (round 4)

@pytest.mark.parametrize("path,body", [
    ("/live/arm", ARM),
    ("/live/ticket/prepare", TICKET),
    ("/live/orders/cancel", {"order_id": "ord-1", "ticker": TICKER, "environment": "production"}),
    ("/live/orders/reconcile", {"client_order_id": "desk-0123456789abcdef", "environment": "production"}),
], ids=["arm", "prepare", "cancel", "reconcile"])
def test_a_click_for_one_environment_is_refused_when_config_names_the_other(desk, token, path, body):
    """The pane showed production; a config-only edit flipped kalshi.live_environment to demo before the click."""
    _save_key(desk, token)
    _save_key(desk, token, "demo")
    write_config(desk.root, {"kalshi": {"live_environment": "demo"}})
    before = (_config(desk.root), _live_files(desk.root))
    response = _call(desk.client, "post", path, body, token)
    assert response.status_code == 409, response.text
    assert "demo" in response.json()["detail"] and "production" in response.json()["detail"]
    assert (_config(desk.root), _live_files(desk.root)) == before
    assert desk.state["transport"].calls == []


def test_a_confirm_edited_on_disk_is_refused_by_the_send_route(desk, token):
    _arm(desk, token)
    desk.answers(NO_POSITION)
    confirm = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token).json()
    path = desk.root / "kalshi_desk" / "live" / "confirms.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored[confirm["client_order_id"]]["count"] = 8
    path.write_text(json.dumps(stored), encoding="utf-8")
    transport = desk.answers(created())
    response = _call(desk.client, "post", "/live/ticket/send", _send_body(confirm), token)
    assert response.status_code == 409 and "changed" in response.json()["detail"]
    assert transport.calls == []


def test_the_send_body_needs_the_terms_digest(desk, token):
    _arm(desk, token)
    desk.answers(NO_POSITION)
    confirm = _call(desk.client, "post", "/live/ticket/prepare", TICKET, token).json()
    transport = desk.answers(created())
    response = _call(desk.client, "post", "/live/ticket/send", {"client_order_id": confirm["client_order_id"]}, token)
    assert response.status_code == 400
    assert transport.calls == []
