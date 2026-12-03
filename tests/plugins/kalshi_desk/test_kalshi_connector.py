"""The Kalshi connector: signed reads, and the one send path with every safety check inside it.

Contract taken from https://docs.kalshi.com/openapi.yaml (v3.39.0) and the order-errors page, read 12/3:
- reads: GET /portfolio/balance, /portfolio/orders (status=resting), /portfolio/fills, /portfolio/positions;
- create: POST /portfolio/events/orders (the legacy /portfolio/orders writes answer 410), V2 body with
  ``side`` bid (buy YES) / ask (sell YES = buy NO at 1 - price), ``count`` and ``price`` as fixed-point strings,
  required ``time_in_force`` and ``self_trade_prevention_type``;
- cancel: DELETE /portfolio/events/orders/{order_id}?market_ticker=... (auto-routed by ticker);
- a 408, any 5xx, a timeout or a dropped connection leaves the outcome UNKNOWN: never resend blindly.

Every request goes to a fake transport. Nothing here can reach Kalshi: the transport is the only way out and
each test supplies its own.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.exceptions import InvalidSignature

from plugins.kalshi_desk import keystore, live
from plugins.kalshi_desk.errors import KalshiError

T0 = datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc)  # 12:00 CT
TICKER = "KXBTC15M-26DEC031215-15"


class FakeTransport:
    """Records every request and answers from a queue. An entry may be an exception to raise."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body,
                           "timeout": timeout})
        if not self.answers:
            raise AssertionError(f"unexpected request {method} {url}")
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        status, payload = answer
        return status, payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")

    def posts(self):
        return [c for c in self.calls if c["method"] == "POST"]


def created(order_id="ord-1", client_order_id="cid-1"):
    return 201, {"order_id": order_id, "client_order_id": client_order_id, "fill_count": "0.00",
                 "remaining_count": "3.00", "ts_ms": 1}


LIVE_ON = {"kalshi": {"mode": "live", "live_orders_enabled": True, "live_order_cap_usd": 5, "live_daily_cap_usd": 8}}


def write_config(home, cfg):
    """The profile's real config.yaml: the connector reads it through Hermes's own loader for its own home."""
    import hermes_yaml
    (home / "config.yaml").write_text(hermes_yaml.safe_dump(cfg), encoding="utf-8")


@pytest.fixture
def desk(homes, keychain, connect):
    from plugins.kalshi_desk import seal
    root, _bot = homes
    public_key = connect(root)
    write_config(root, LIVE_ON)
    seal.seal_from_desk(root, True, 500, 800)  # what the owner's desk does when a person arms it ($5 / $8)
    state = {"now": T0}

    def make(*answers, cfg=None):
        if cfg is not None:
            write_config(root, cfg)
        transport = FakeTransport(*answers)
        conn = live.Connector(transport=transport, now=lambda: state["now"])
        return conn, transport
    make.state = state
    make.set_config = lambda cfg: write_config(root, cfg)
    make.public_key = public_key
    make.root = root
    return make


def _verify_signature(public_key, call, path):
    headers = call["headers"]
    text = f"{headers['KALSHI-ACCESS-TIMESTAMP']}{call['method']}{path}".encode()
    public_key.verify(base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"]), text)


# ---------------------------------------------------------------- reads

def test_balance_is_a_signed_get_to_the_production_trade_api(desk, key_id):
    conn, transport = desk((200, {"balance": 12345, "balance_dollars": "123.45", "portfolio_value": 0,
                                  "portfolio_value_dollars": "10.00", "updated_ts": 1}))
    answer = conn.balance()
    assert answer["balance_cents"] == 12345 and answer["balance_dollars"] == "123.45"
    call = transport.calls[0]
    assert call["method"] == "GET"
    assert call["url"] == "https://external-api.kalshi.com/trade-api/v2/portfolio/balance"
    assert call["headers"]["KALSHI-ACCESS-KEY"] == key_id
    assert call["headers"]["KALSHI-ACCESS-TIMESTAMP"] == str(int(T0.timestamp() * 1000))
    _verify_signature(desk.public_key, call, "/trade-api/v2/portfolio/balance")
    assert call["body"] is None


def test_demo_environment_uses_the_demo_server_with_the_demo_key_only(desk, homes, connect):
    transport = FakeTransport((200, {"balance": 1, "balance_dollars": "0.01", "portfolio_value": 0,
                                     "updated_ts": 1}))
    conn = live.Connector(transport=transport, now=lambda: T0, environment="demo")
    with pytest.raises(KalshiError) as exc:  # only the production key is saved: demo never borrows it
        conn.balance()
    assert exc.value.status == 409 and transport.calls == []
    demo_public = connect(homes[0], "demo")
    conn.balance()
    assert transport.calls[0]["url"] == "https://external-api.demo.kalshi.co/trade-api/v2/portfolio/balance"
    _verify_signature(demo_public, transport.calls[0], "/trade-api/v2/portfolio/balance")
    with pytest.raises(InvalidSignature):
        _verify_signature(desk.public_key, transport.calls[0], "/trade-api/v2/portfolio/balance")


def test_an_unknown_environment_is_refused(desk, homes):
    with pytest.raises(KalshiError):
        live.Connector(transport=FakeTransport(), environment="https://evil.example")


def test_open_orders_reads_resting_orders_across_pages_and_signs_without_the_query(desk):
    conn, transport = desk(
        (200, {"orders": [{"order_id": "a", "status": "resting"}], "cursor": "next"}),
        (200, {"orders": [{"order_id": "b", "status": "resting"}], "cursor": ""}),
    )
    answer = conn.open_orders()
    assert [o["order_id"] for o in answer["orders"]] == ["a", "b"]
    assert answer["complete"] is True
    first, second = transport.calls
    assert parse_qs(urlsplit(first["url"]).query)["status"] == ["resting"]
    assert parse_qs(urlsplit(second["url"]).query)["cursor"] == ["next"]
    _verify_signature(desk.public_key, second, "/trade-api/v2/portfolio/orders")


def test_fills_and_positions_hit_their_documented_paths(desk):
    conn, transport = desk((200, {"fills": [{"fill_id": "f"}], "cursor": ""}),
                           (200, {"market_positions": [{"ticker": TICKER, "position_fp": "3.00"}],
                                  "event_positions": [], "cursor": ""}))
    assert conn.fills()["fills"] == [{"fill_id": "f"}]
    assert conn.positions()["market_positions"][0]["ticker"] == TICKER
    assert urlsplit(transport.calls[0]["url"]).path == "/trade-api/v2/portfolio/fills"
    positions = urlsplit(transport.calls[1]["url"])
    assert positions.path == "/trade-api/v2/portfolio/positions"
    assert parse_qs(positions.query)["count_filter"] == ["position"]


def test_a_rejected_read_names_kalshis_code_and_never_the_key(desk, key_id):
    conn, _transport = desk((401, {"error": {"code": "authentication_error", "message": "We could not",
                                             "details": "INCORRECT_API_KEY_SIGNATURE"}}))
    with pytest.raises(KalshiError) as exc:
        conn.balance()
    assert "INCORRECT_API_KEY_SIGNATURE" in str(exc.value)
    assert key_id not in str(exc.value)


def test_a_read_timeout_is_an_error_not_a_retry(desk):
    conn, transport = desk(TimeoutError("timed out"))
    with pytest.raises(KalshiError):
        conn.balance()
    assert len(transport.calls) == 1


def test_a_bot_profile_home_never_reaches_the_transport(homes, connect, monkeypatch):
    root, bot = homes
    connect(root)
    write_config(bot, LIVE_ON)
    monkeypatch.setenv("HERMES_HOME", str(bot))  # served for the bot's profile
    transport = FakeTransport()
    with pytest.raises(KalshiError) as exc:
        live.Connector(transport=transport, now=lambda: T0)
    assert exc.value.status == 403
    assert transport.calls == []


def test_the_connector_takes_no_home_or_config_of_its_own_choosing():
    import inspect
    params = set(inspect.signature(live.Connector).parameters)
    assert params.isdisjoint({"home", "config", "config_reader", "cfg"}), params


def test_the_connector_reads_only_its_own_homes_config(desk, homes):
    root, bot = homes
    write_config(bot, LIVE_ON)  # the bot's config says on ...
    conn, transport = desk(cfg={"kalshi": {}})  # ... the owner's says nothing
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert "Paper mode (kalshi.mode)" in str(exc.value)
    assert transport.calls == []


def test_a_connector_whose_request_scope_moves_to_another_profile_refuses(desk, homes, monkeypatch):
    root, bot = homes
    write_config(bot, LIVE_ON)
    conn, transport = desk()
    monkeypatch.setenv("HERMES_HOME", str(bot))  # same object, now asked under the bot's profile
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status == 409 and "profile" in str(exc.value)
    assert transport.calls == []


@pytest.mark.parametrize("method,path", [
    ("POST", "/portfolio/intra_exchange_instance_transfer"),
    ("DELETE", "/api_keys/abc"),
    ("POST", "/portfolio/orders"),
    ("DELETE", "/portfolio/events/orders"),
    ("DELETE", "/portfolio/events/orders/../../api_keys/x"),
    ("GET", "/portfolio/withdrawals"),
])
def test_only_the_documented_desk_endpoints_can_be_signed(desk, method, path):
    conn, transport = desk()
    with pytest.raises(KalshiError):
        conn._prepare(method, path)
    assert transport.calls == []


@pytest.mark.parametrize("method,path", [("POST", "/portfolio/events/orders"),
                                         ("DELETE", "/portfolio/events/orders/ord-1")])
def test_a_write_is_never_signed_without_the_guarded_paths_clearance(desk, method, path):
    """The seal, caps, key and journal checks live in ``create_order``; a direct call to the signer must not skip
    them. Without the clearance only ``_send_gate`` and ``cancel_order`` mint, a write is refused before signing."""
    conn, transport = desk()

    class LookAlike:
        method, path, credentials = "POST", "/portfolio/events/orders", None
    for cleared in (None, LookAlike(), {"method": method, "path": path}):
        with pytest.raises(KalshiError) as exc:
            conn._prepare(method, path, body={"ticker": TICKER}, cleared=cleared)
        assert exc.value.status == 403
    assert transport.calls == []


# (the static no-other-signer hold over the whole package lives in test_kalshi_write_boundary.py)


# ---------------------------------------------------------------- send gate

def _order(conn, cid="cid-1", side="yes", price=56, count=3, ticker=TICKER):
    return conn.create_order(client_order_id=cid, ticker=ticker, side=side, price_cents=price, count=count)


def test_a_yes_buy_sends_the_documented_v2_body_once(desk):
    conn, transport = desk(created())
    result = _order(conn)
    assert result["state"] == "accepted" and result["order_id"] == "ord-1"
    # 3 x 56c = $1.68; taker fee 0.07 x 3 x 0.56 x 0.44 = $0.051744, rounded up = $0.06
    assert (result["contract_cents"], result["fee_cents"], result["cost_cents"]) == (168, 6, 174)
    (call,) = transport.calls
    assert call["method"] == "POST"
    assert call["url"] == "https://external-api.kalshi.com/trade-api/v2/portfolio/events/orders"
    assert call["headers"]["Content-Type"] == "application/json"
    _verify_signature(desk.public_key, call, "/trade-api/v2/portfolio/events/orders")
    assert json.loads(call["body"]) == {
        "ticker": TICKER, "client_order_id": "cid-1", "side": "bid", "count": "3", "price": "0.56",
        "time_in_force": "good_till_canceled", "self_trade_prevention_type": "taker_at_cross",
    }


def test_a_no_buy_is_an_ask_at_one_minus_the_no_price(desk):
    conn, transport = desk(created())
    result = _order(conn, side="no", price=40, count=3)
    body = json.loads(transport.calls[0]["body"])
    assert body["side"] == "ask" and body["price"] == "0.60"
    # 3 x 40c = $1.20; fee 0.07 x 3 x 0.40 x 0.60 = $0.0504, rounded up = $0.06
    assert (result["contract_cents"], result["fee_cents"], result["cost_cents"]) == (120, 6, 126)


@pytest.mark.parametrize("cfg,why", [
    ({"kalshi": {"live_orders_enabled": True, "live_order_cap_usd": 5, "live_daily_cap_usd": 8}}, "Paper mode"),
    ({"kalshi": {"mode": "paper", "live_orders_enabled": True, "live_order_cap_usd": 5, "live_daily_cap_usd": 8}},
     "Paper mode"),
    ({"kalshi": {"mode": "live", "live_order_cap_usd": 5, "live_daily_cap_usd": 8}}, "live_orders_enabled"),
    ({"kalshi": {"mode": "live", "live_orders_enabled": False, "live_order_cap_usd": 5, "live_daily_cap_usd": 8}},
     "live_orders_enabled"),
    ({"kalshi": {"mode": "live", "live_orders_enabled": "yes", "live_order_cap_usd": 5, "live_daily_cap_usd": 8}},
     "live_orders_enabled"),
    ({"kalshi": {"mode": "live", "live_orders_enabled": True, "live_daily_cap_usd": 8}}, "live_order_cap_usd"),
    ({"kalshi": {"mode": "live", "live_orders_enabled": True, "live_order_cap_usd": 5}}, "live_daily_cap_usd"),
    ({"kalshi": {"mode": "live", "live_orders_enabled": True, "live_order_cap_usd": 0, "live_daily_cap_usd": 8}},
     "live_order_cap_usd"),
    ({"kalshi": {"mode": "live", "live_orders_enabled": True, "live_order_cap_usd": 5, "live_daily_cap_usd": -1}},
     "live_daily_cap_usd"),
    ({"kalshi": {"mode": "live", "live_orders_enabled": True, "live_order_cap_usd": "lots",
                 "live_daily_cap_usd": 8}}, "live_order_cap_usd"),
    ({"kalshi": {"mode": "live", "live_orders_enabled": True, "live_order_cap_usd": "nan",
                 "live_daily_cap_usd": 8}}, "live_order_cap_usd"),
])
def test_send_is_refused_without_live_mode_the_switch_and_both_caps(desk, cfg, why):
    conn, transport = desk(cfg=cfg)
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert why in str(exc.value)
    assert transport.calls == []
    assert conn.journal_rows() == []


def test_send_is_refused_without_a_stored_key(desk):
    conn, transport = desk()
    keystore.KeyStore(desk.root).clear()
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status == 403
    assert transport.calls == []


def test_the_switch_is_read_at_send_time_not_when_the_connector_was_built(desk):
    conn, transport = desk(created())
    _order(conn, cid="cid-1")
    desk.set_config({"kalshi": {**LIVE_ON["kalshi"], "live_orders_enabled": None}})
    with pytest.raises(KalshiError):
        _order(conn, cid="cid-2")
    assert len(transport.posts()) == 1


def test_an_order_over_the_per_order_cap_is_not_sent(desk):
    conn, transport = desk()
    with pytest.raises(KalshiError) as exc:
        _order(conn, price=60, count=9)  # $5.40 > $5 cap
    assert "live_order_cap_usd" in str(exc.value)
    assert transport.calls == []


def test_the_per_order_cap_counts_the_worst_case_taker_fee(desk):
    conn, transport = desk()
    # 9 x 55c = $4.95 fits a $5 cap on contract cost alone; the fee (0.07 x 9 x 0.55 x 0.45 = $0.155925,
    # rounded up = $0.16) takes it to $5.11
    with pytest.raises(KalshiError) as exc:
        _order(conn, price=55, count=9)
    text = str(exc.value)
    assert "$4.95" in text and "$0.16" in text and "$5.11" in text
    assert "taker fee" in text and "outside this desk" in text
    assert transport.calls == []


def test_the_daily_cap_counts_accepted_and_unknown_orders_but_not_rejected_ones(desk):
    # each order: 6 x 50c = $3.00 + fee (0.07 x 6 x 0.25 = $0.105, rounded up $0.11) = $3.11
    conn, transport = desk(
        created("o1", "a"),                                                        # $3.11 accepted
        (400, {"error": {"code": "insufficient_balance", "message": "x"}}),        # $3.11 rejected
        TimeoutError("timed out"),                                                 # $3.11 unknown
    )
    assert _order(conn, cid="a", price=50, count=6)["state"] == "accepted"
    assert _order(conn, cid="b", price=50, count=6)["state"] == "rejected"
    assert _order(conn, cid="c", price=50, count=6)["state"] == "unknown"
    assert conn.spent_today_cents() == 622
    with pytest.raises(KalshiError) as exc:
        _order(conn, cid="d", price=50, count=6)  # $6.22 + $3.11 > $8
    text = str(exc.value)
    assert "live_daily_cap_usd" in text and "$6.22" in text and "$3.11" in text
    assert "taker fee" in text and "outside this desk" in text
    assert len(transport.posts()) == 3


def test_the_day_is_the_desks_central_time_day(desk):
    conn, transport = desk(created("o1", "a"), created("o2", "b"))
    desk.state["now"] = datetime(2026, 12, 3, 5, 30, tzinfo=timezone.utc)   # 11:30 PM CT on 12/2
    _order(conn, cid="a", price=50, count=9)                                # $4.50 + $0.16 fee on 12/2
    desk.state["now"] = datetime(2026, 12, 3, 6, 30, tzinfo=timezone.utc)   # 12:30 AM CT on 12/3
    assert conn.spent_today_cents() == 0
    _order(conn, cid="b", price=50, count=9)
    assert len(transport.posts()) == 2


@pytest.mark.parametrize("first", [created("o1", "dup"), (400, {"error": {"code": "invalid_price"}}),
                                   TimeoutError("timed out"), (503, {"error": {"code": "service_unavailable"}})])
def test_a_client_order_id_is_sent_at_most_once_whatever_happened(desk, first):
    conn, transport = desk(first)
    _order(conn, cid="dup", price=10, count=1)
    with pytest.raises(KalshiError) as exc:
        _order(conn, cid="dup", price=10, count=1)
    assert exc.value.status == 409
    assert len(transport.posts()) == 1


def test_a_restarted_connector_still_refuses_a_used_client_order_id(desk):
    conn, transport = desk(TimeoutError("timed out"))
    _order(conn, cid="dup", price=10, count=1)
    again, again_transport = desk()
    with pytest.raises(KalshiError):
        _order(again, cid="dup", price=10, count=1)
    assert again_transport.calls == []


@pytest.mark.parametrize("answer", [
    TimeoutError("timed out"), ConnectionResetError("dropped"), OSError("socket closed"),
    (408, {"code": "context_canceled"}), (500, {"error": {"code": "internal_server_error"}}),
    (503, {"error": {"code": "service_unavailable"}}), (504, b"gateway timeout"),
    (409, {"error": {"code": "order_already_exists"}}),
    (201, b"not json"), (201, {"client_order_id": "cid-1"}), (200, {"order_id": "x"}),
])
def test_an_unknown_outcome_is_reported_unknown_and_never_resent(desk, answer):
    conn, transport = desk(answer)
    result = _order(conn)
    assert result["state"] == "unknown"
    assert "not re-sent" in result["message"]
    assert len(transport.calls) == 1
    assert conn.journal_rows()[-1]["state"] == "unknown"


@pytest.mark.parametrize("status,code", [(400, "insufficient_balance"), (400, "invalid_price"), (401, "authentication_error"),
                                         (403, "permission_denied"), (404, "market_not_found"), (409, "market_inactive"),
                                         (410, "deprecated_v1_order_endpoint"), (429, "too_many_requests")])
def test_a_rejection_is_reported_with_kalshis_code(desk, status, code):
    conn, _transport = desk((status, {"error": {"code": code, "message": "m"}}))
    result = _order(conn)
    assert result["state"] == "rejected" and result["kalshi_code"] == code


@pytest.mark.parametrize("kwargs", [
    {"price": 0}, {"price": 100}, {"price": 55.5}, {"price": "56"}, {"price": True},
    {"count": 0}, {"count": -1}, {"count": 1.5}, {"count": True},
    {"side": "buy"}, {"side": "YES "}, {"ticker": ""}, {"ticker": "../x"},
    {"cid": ""}, {"cid": "x" * 65}, {"cid": "has space"}, {"cid": None},
])
def test_a_malformed_order_is_refused_before_anything_is_sent(desk, kwargs):
    conn, transport = desk()
    args = {"cid": "cid-1", "side": "yes", "price": 56, "count": 3, "ticker": TICKER, **kwargs}
    with pytest.raises(KalshiError) as exc:
        conn.create_order(client_order_id=args["cid"], ticker=args["ticker"], side=args["side"],
                          price_cents=args["price"], count=args["count"])
    assert exc.value.status == 400
    assert transport.calls == []
    assert conn.journal_rows() == []


@pytest.mark.parametrize("key", ["live_order_cap_usd", "live_daily_cap_usd"])
def test_a_huge_exponent_cap_is_a_named_refusal_not_a_raw_exception(desk, key):
    conn, transport = desk(cfg={"kalshi": {**LIVE_ON["kalshi"], key: "1e999999999999"}})
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status == 400 and f"kalshi.{key}" in str(exc.value) and "Nothing was sent" in str(exc.value)
    assert transport.calls == []
    assert conn.journal_rows() == []


def test_the_journal_holds_no_key_material(desk, key_id):
    conn, _transport = desk(created())
    _order(conn)
    text = (desk.root / "kalshi_desk" / "live" / "orders.jsonl").read_text(encoding="utf-8")
    assert key_id not in text and "SIGNATURE" not in text


# ---------------------------------------------------------------- journal: lock, ordering, damage

def _race(desk, monkeypatch, lock, cid_a, cid_b, price, count):
    """Two sends at once. Thread A is held right before its "sending" line until B has run the daily-cap read (or
    1 s passes). With the real lock B cannot get there while A holds it; with a no-op lock B checks the journal
    before A has written to it, which is exactly the double send the lock exists to stop."""
    import threading
    from contextlib import contextmanager

    from plugins.kalshi_desk import journal

    if lock == "noop":
        @contextmanager
        def no_lock(self):
            yield
        monkeypatch.setattr(journal.Journal, "locked", no_lock)
    b_checked, a_waiting = threading.Event(), threading.Event()
    real_spent, real_append = journal.Journal.spent_cents, journal.Journal.append

    def spent(self, day):
        result = real_spent(self, day)
        if threading.current_thread().name == "B":
            b_checked.set()
        return result

    def append(self, row):
        if row.get("state") == "sending" and threading.current_thread().name == "A":
            a_waiting.set()
            b_checked.wait(1.0)
        return real_append(self, row)

    monkeypatch.setattr(journal.Journal, "spent_cents", spent)
    monkeypatch.setattr(journal.Journal, "append", append)
    conn_a, transport_a = desk(created("o1", cid_a))
    conn_b, transport_b = desk(created("o2", cid_b))
    outcomes = {}

    def run(name, conn, cid):
        try:
            outcomes[name] = _order(conn, cid=cid, price=price, count=count)["state"]
        except KalshiError as exc:
            outcomes[name] = exc.status

    a = threading.Thread(target=run, args=("A", conn_a, cid_a), name="A")
    b = threading.Thread(target=run, args=("B", conn_b, cid_b), name="B")
    a.start()
    assert a_waiting.wait(5)
    b.start()
    a.join(10)
    b.join(10)
    return len(transport_a.posts()) + len(transport_b.posts()), outcomes


@pytest.mark.parametrize("lock,sends", [("real", 1), ("noop", 2)])
def test_two_concurrent_sends_of_one_client_order_id_go_out_once(desk, monkeypatch, lock, sends):
    total, outcomes = _race(desk, monkeypatch, lock, "same-id", "same-id", price=10, count=1)
    assert total == sends
    if lock == "real":
        assert outcomes == {"A": "accepted", "B": 409}


@pytest.mark.parametrize("lock,sends", [("real", 1), ("noop", 2)])
def test_two_concurrent_sends_cannot_both_fit_under_the_daily_cap(desk, monkeypatch, lock, sends):
    # each: 8 x 50c = $4.00 + $0.14 fee = $4.14; two = $8.28 > the $8 daily cap
    total, outcomes = _race(desk, monkeypatch, lock, "id-a", "id-b", price=50, count=8)
    assert total == sends
    if lock == "real":
        assert outcomes == {"A": "accepted", "B": 403}


def test_the_file_lock_alone_serializes_two_journals(desk, monkeypatch):
    """With the in-process lock taken out, the OS file lock still keeps a second journal out (two processes)."""
    import threading
    import time
    from contextlib import nullcontext

    from plugins.kalshi_desk import journal

    monkeypatch.setattr(journal, "_THREAD_LOCK", nullcontext())
    directory = desk.root / "kalshi_desk" / "live"
    first, second = journal.Journal(directory), journal.Journal(directory)
    held, times = threading.Event(), {}

    def hold():
        with first.locked():
            held.set()
            time.sleep(0.5)
            times["released"] = time.monotonic()

    def wait():
        held.wait(5)
        with second.locked():
            times["acquired"] = time.monotonic()

    threads = [threading.Thread(target=hold), threading.Thread(target=wait)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert times["acquired"] >= times["released"]


def test_the_sending_line_is_on_disk_when_the_transport_is_called(desk):
    journal_file = desk.root / "kalshi_desk" / "live" / "orders.jsonl"
    seen = {}

    class Checking(FakeTransport):
        def __call__(self, method, url, headers, body, timeout):
            rows = [json.loads(line) for line in journal_file.read_text(encoding="utf-8").splitlines()]
            seen["rows"] = [(row["client_order_id"], row["state"]) for row in rows]
            return super().__call__(method, url, headers, body, timeout)

    conn, _transport = desk()
    conn._transport = Checking(created())
    _order(conn, cid="cid-1")
    assert seen["rows"] == [("cid-1", "sending")]


def test_a_torn_journal_line_refuses_every_send_with_a_named_recovery(desk):
    conn, transport = desk(created())
    _order(conn, cid="whole")
    journal_file = desk.root / "kalshi_desk" / "live" / "orders.jsonl"
    with open(journal_file, "a", encoding="utf-8") as fd:
        fd.write('{"client_order_id":"torn","kind":"create","st')  # a crash mid-append
    again, again_transport = desk()
    with pytest.raises(KalshiError) as exc:
        _order(again, cid="next")
    text = str(exc.value)
    assert "JOURNAL DAMAGED" in text and "line 3" in text and str(journal_file) in text
    assert "remove only the damaged line" in text and "Kalshi" in text
    assert again_transport.calls == []


def test_a_cancel_after_a_torn_line_survives_the_named_repair(desk):
    """Cancel is allowed while sends are refused, so it can be the next append after a crash. It must start its own
    line: the repair the refusal names (remove only the damaged line) must not also delete the cancel's record."""
    import re
    conn, _transport = desk(created())
    _order(conn, cid="whole")
    journal_file = desk.root / "kalshi_desk" / "live" / "orders.jsonl"
    with open(journal_file, "a", encoding="utf-8") as fd:
        fd.write('{"client_order_id":"torn","kind":"create","st')  # a crash mid-append
    canceler, _cancel_transport = desk((200, {"order_id": "ord-1", "reduced_by": "3.00", "ts_ms": 1}))
    assert canceler.cancel_order("ord-1", TICKER)["state"] == "canceled"
    with pytest.raises(KalshiError) as exc:
        canceler.journal_rows()
    damaged = int(re.search(r"line (\d+) of", str(exc.value)).group(1))
    lines = journal_file.read_text(encoding="utf-8").splitlines()
    del lines[damaged - 1]  # exactly the repair the message asks a person to make
    journal_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rows = canceler.journal_rows()
    assert [(r["kind"], r["state"]) for r in rows if r["kind"] == "cancel"] == [("cancel", "sending"),
                                                                              ("cancel", "canceled")]
    assert [r["client_order_id"] for r in rows if r["kind"] == "create"] == ["whole", "whole"]


def _slow_split_writes(monkeypatch):
    """Each append's bytes go out in two OS writes with a pause between, the way a C runtime append can when two
    handles write at once. Without the append lock, two appenders interleave inside a line."""
    import time

    from plugins.kalshi_desk import journal

    def split(fd, data):
        half = len(data) // 2
        fd.write(data[:half])
        fd.flush()
        time.sleep(0.002)
        fd.write(data[half:])
    monkeypatch.setattr(journal, "_write_line", split)


@pytest.mark.parametrize("thread_lock", ["real", "file-lock-only"])
def test_appends_from_two_writers_never_share_or_tear_a_line(desk, monkeypatch, thread_lock):
    """A cancel appends without the send lock, so its row can land while a send's row is being written. The append
    lock keeps every row whole, across threads and (the file lock alone) across processes."""
    import threading
    from contextlib import nullcontext

    from plugins.kalshi_desk import journal

    _slow_split_writes(monkeypatch)
    if thread_lock == "file-lock-only":
        monkeypatch.setattr(journal, "_APPEND_THREAD_LOCK", nullcontext())
    directory = desk.root / "kalshi_desk" / "live"
    pad = "x" * 300
    errors = []

    def write(name):
        try:
            writer = journal.Journal(directory)
            for number in range(15):
                writer.append({"kind": "cancel", "order_id": f"{name}-{number}", "state": "sending", "pad": pad})
        except BaseException as exc:  # a writer that dies must fail this test by name, not vanish as a warning
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    threads = [threading.Thread(target=write, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert errors == []
    rows = journal.Journal(directory).rows()
    assert sorted(row["order_id"] for row in rows) == sorted(f"{n}-{i}" for n in "ab" for i in range(15))


def test_a_cancel_never_waits_on_a_send_holding_the_journal(desk):
    """The append lock is not the send lock: a cancel goes out while a send holds ``locked()``."""
    import threading
    import time

    conn, _transport = desk((200, {"order_id": "ord-1", "reduced_by": "1.00", "ts_ms": 1}))
    holding, release = threading.Event(), threading.Event()

    def send_window():
        with conn._journal.locked():
            holding.set()
            release.wait(10)
    holder = threading.Thread(target=send_window)
    holder.start()
    try:
        assert holding.wait(5)
        started = time.monotonic()
        assert conn.cancel_order("ord-1", TICKER)["state"] == "canceled"
        assert time.monotonic() - started < 2
    finally:
        release.set()
        holder.join(10)


def test_a_journal_lock_that_never_frees_is_a_named_refusal(desk, monkeypatch):
    from plugins.kalshi_desk import filelock

    def busy(*_args, **_kwargs):
        raise OSError(36, "Resource deadlock avoided")  # what msvcrt.locking LK_LOCK raises after ~10 s
    if filelock.fcntl:
        monkeypatch.setattr(filelock.fcntl, "flock", busy)
    else:
        monkeypatch.setattr(filelock.msvcrt, "locking", busy)
    conn, transport = desk()
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status == 503 and "JOURNAL BUSY" in str(exc.value) and "Nothing was sent" in str(exc.value)
    assert transport.calls == []


@pytest.mark.parametrize("answer", [ValueError("odd"), RuntimeError("odd"), KeyError("odd"), ("abc", b"{}"),
                                    (None, b"{}")], ids=["ValueError", "RuntimeError", "KeyError", "text-status",
                                                         "no-status"])
def test_any_failure_after_the_sending_line_is_unknown_not_a_traceback(desk, answer):
    conn, transport = desk(answer)
    result = _order(conn)
    assert result["state"] == "unknown" and "not re-sent" in result["message"]
    assert len(transport.calls) == 1
    assert [row["state"] for row in conn.journal_rows()] == ["sending", "unknown"]


def test_an_outcome_that_cannot_be_journaled_is_a_named_unknown(desk, monkeypatch):
    from plugins.kalshi_desk import journal
    real_append = journal.Journal.append

    def append(self, row):
        if row.get("state") != "sending":
            raise OSError(28, "No space left on device")
        return real_append(self, row)

    monkeypatch.setattr(journal.Journal, "append", append)
    conn, transport = desk(created())
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    text = str(exc.value)
    assert "UNKNOWN" in text and "not re-sent" in text and "still counted" in text
    assert len(transport.calls) == 1
    assert [row["state"] for row in conn.journal_rows()] == ["sending"]


def test_send_is_refused_while_the_key_id_is_not_saved(desk):
    conn, transport = desk()
    keystore.KeyStore(desk.root).generate(replace=True)  # a new pair, not yet registered: no Key ID
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status == 403 and str(exc.value) == "Connect your Kalshi account first. Nothing was sent."
    assert transport.calls == [] and conn.journal_rows() == []


def test_send_is_refused_for_a_key_the_last_test_found_read_only(desk):
    store = keystore.KeyStore(desk.root)
    assert store.record_test(True, "Connected. Cash $1.00.", ["read"], store.identity()) is True
    conn, transport = desk()
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status == 403 and str(exc.value) == "This key is read-only. Nothing was sent."
    assert transport.calls == [] and conn.journal_rows() == []
    assert store.record_test(True, "Connected. Cash $1.00.", ["read", "write::trade"], store.identity()) is True
    conn, transport = desk(created())
    assert _order(conn)["state"] == "accepted", "a key that may trade sends"


BALANCE = (200, {"balance": 1879212, "portfolio_value": 0, "updated_ts": 1})


def test_the_key_test_is_a_signed_balance_read_then_the_key_list_and_never_an_order(desk, key_id):
    keys = (200, {"api_keys": [{"api_key_id": "someone-else", "name": "x", "scopes": ["read", "write"]},
                               {"api_key_id": key_id, "name": "desk", "scopes": ["read"]}]})
    conn, transport = desk(BALANCE, keys)
    assert conn.test_key() == {"ok": True, "message": "Connected. Cash $18,792.12.", "scopes": ["read"]}
    assert [(call["method"], urlsplit(call["url"]).path) for call in transport.calls] == [
        ("GET", "/trade-api/v2/portfolio/balance"), ("GET", "/trade-api/v2/api_keys")]
    for call, path in zip(transport.calls, ("/trade-api/v2/portfolio/balance", "/trade-api/v2/api_keys")):
        _verify_signature(desk.public_key, call, path)
        assert call["body"] is None
    assert conn.journal_rows() == []


@pytest.mark.parametrize("answers,message", [
    (((404, {"error": {"code": "not_found", "message": "not found"}}),),
     "Kalshi production does not know this Key ID. A key registered on Kalshi demo works only there; register the "
     "public key on Kalshi production, or switch the desk to demo."),
    (((401, {"error": {"code": "authentication_error"}}),),
     "Kalshi production did not accept the signature for this Key ID. Check that the Key ID is the one Kalshi showed "
     "for the public key this desk made."),
    (((403, {"error": {"code": "forbidden"}}),),
     "Kalshi production says this key may not read your balance. Give the key read access on Kalshi's API keys "
     "page, then test again."),
    ((TimeoutError("timed out"),),
     "Kalshi production did not answer within 10 seconds. Nothing changed; test again."),
    (((503, {"error": {"code": "service_unavailable"}}),),
     "Kalshi production answered 503 service_unavailable. Nothing changed; test again."),
])
def test_a_failed_key_test_answers_in_one_sentence_and_reads_nothing_more(desk, key_id, answers, message):
    conn, transport = desk(*answers)
    answer = conn.test_key()
    assert answer == {"ok": False, "message": message, "scopes": None}
    assert len(transport.calls) == 1 and key_id not in message


def test_a_key_list_kalshi_refuses_leaves_the_scopes_unknown(desk):
    conn, _transport = desk(BALANCE, (403, {"error": {"code": "forbidden"}}))
    assert conn.test_key() == {"ok": True, "message": "Connected. Cash $18,792.12.", "scopes": None}
    conn, _transport = desk(BALANCE, TimeoutError("timed out"))
    assert conn.test_key()["scopes"] is None


def test_a_damaged_key_file_is_named_damaged_not_missing(desk):
    conn, transport = desk()
    (desk.root / "kalshi_desk" / "live" / "credentials.json").write_text("{not json", encoding="utf-8")
    assert keystore.KeyStore(desk.root).presence() == {"api_key_id": "damaged", "private_key": "damaged"}
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert "damaged" in str(exc.value) and "no Kalshi key" not in str(exc.value)
    assert transport.calls == []


# ---------------------------------------------------------------- cancel and reconcile

def test_cancel_works_with_the_switch_off_and_routes_by_ticker(desk):
    off = {"kalshi": {"live_orders_enabled": None}}
    conn, transport = desk((200, {"order_id": "ord-1", "client_order_id": "c", "reduced_by": "3.00", "ts_ms": 1}),
                           cfg=off)
    result = conn.cancel_order("ord-1", TICKER)
    assert result["state"] == "canceled" and result["reduced_by"] == "3.00"
    (call,) = transport.calls
    assert call["method"] == "DELETE"
    url = urlsplit(call["url"])
    assert url.path == "/trade-api/v2/portfolio/events/orders/ord-1"
    assert parse_qs(url.query) == {"market_ticker": [TICKER]}
    _verify_signature(desk.public_key, call, "/trade-api/v2/portfolio/events/orders/ord-1")


@pytest.mark.parametrize("order_id", ["", "../api_keys/x", "a/b", "a?b=c", "x" * 200])
def test_a_malformed_order_id_is_never_put_in_a_path(desk, order_id):
    conn, transport = desk()
    with pytest.raises(KalshiError):
        conn.cancel_order(order_id, TICKER)
    assert transport.calls == []


def test_a_cancel_404_says_the_order_was_not_found_and_may_still_rest(desk):
    conn, _transport = desk((404, {"error": {"code": "not_found", "message": "m"}}))
    result = conn.cancel_order("ord-1", TICKER)
    assert result["state"] == "not_found"


def test_a_cancel_timeout_is_unknown_and_sent_once(desk):
    conn, transport = desk(TimeoutError("timed out"))
    assert conn.cancel_order("ord-1", TICKER)["state"] == "unknown"
    assert len(transport.calls) == 1


def test_reconcile_finds_an_unknown_order_by_client_order_id_with_reads_only(desk):
    conn, transport = desk(
        TimeoutError("timed out"),
        (200, {"orders": [{"order_id": "other", "client_order_id": "zzz", "status": "resting"},
                          {"order_id": "ord-9", "client_order_id": "cid-1", "status": "resting"}], "cursor": ""}),
    )
    assert _order(conn)["state"] == "unknown"
    result = conn.reconcile("cid-1")
    assert result["state"] == "accepted" and result["order_id"] == "ord-9"
    get = transport.calls[1]
    assert get["method"] == "GET" and urlsplit(get["url"]).path == "/trade-api/v2/portfolio/orders"
    assert parse_qs(urlsplit(get["url"]).query)["ticker"] == [TICKER]
    assert len(transport.posts()) == 1
    assert conn.journal_rows()[-1]["state"] == "accepted"


def test_reconcile_that_finds_nothing_leaves_it_unknown_and_sends_nothing(desk):
    conn, transport = desk(TimeoutError("timed out"), (200, {"orders": [], "cursor": ""}))
    _order(conn)
    result = conn.reconcile("cid-1")
    assert result["state"] == "unknown"
    assert len(transport.posts()) == 1


def test_reconcile_of_an_id_the_desk_never_sent_is_refused(desk):
    conn, transport = desk()
    with pytest.raises(KalshiError):
        conn.reconcile("never-sent")
    assert transport.calls == []


# ---------------------------------------------------------------- the real transport, against loopback only

def test_the_real_transport_does_not_follow_a_redirect():
    """A redirect would carry the signed headers to another URL; the transport must hand back the 3xx."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _body = live.urllib_transport("GET", f"http://127.0.0.1:{server.server_port}/start",
                                              {"KALSHI-ACCESS-KEY": "k"}, None, 5)
    finally:
        server.shutdown()
        server.server_close()
    assert status == 302
    assert hits == ["/start"]
