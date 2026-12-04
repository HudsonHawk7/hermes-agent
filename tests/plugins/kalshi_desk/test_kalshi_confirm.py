"""One client order id per confirm, minted by the server when the confirm is prepared, never by the caller.

``prepare_order`` checks everything a send would (switch, seal, caps, key), mints the id, stores the confirm's
exact terms, reads the position on that market for the netting warning, and answers with what the confirm dialog
must say. ``send_prepared`` takes only that id and sends those stored terms once. A double click, a retry or a
restart cannot send twice (the journal refuses a used id), and a confirm cannot be sent after it expires.
Every request goes to a fake transport.
"""
from __future__ import annotations

import json
import re
from datetime import timedelta

import pytest

from plugins.kalshi_desk import live
from plugins.kalshi_desk.errors import KalshiError
from tests.plugins.kalshi_desk.test_kalshi_connector import LIVE_ON, T0, TICKER, created, desk

NO_POSITION = (200, {"market_positions": [], "event_positions": [], "cursor": ""})


def held(position_fp, netting_enabled=True, ticker=TICKER):
    return (200, {"market_positions": [{"ticker": ticker, "position_fp": position_fp,
                                        "netting_enabled": netting_enabled}], "event_positions": [], "cursor": ""})


def _prepare(conn, side="yes", price=56, count=3, ticker=TICKER):
    return conn.prepare_order(ticker=ticker, side=side, price_cents=price, count=count)


def test_prepare_mints_the_client_order_id_on_the_server_and_sends_nothing(desk):
    conn, transport = desk(NO_POSITION, NO_POSITION)
    first, second = _prepare(conn), _prepare(conn)
    assert first["client_order_id"] != second["client_order_id"]
    for confirm in (first, second):
        assert re.fullmatch(r"[A-Za-z0-9_\-:+=/]{1,64}", confirm["client_order_id"])
    assert transport.posts() == []
    assert conn.journal_rows() == []
    assert "client_order_id" not in live.Connector.prepare_order.__code__.co_varnames[:5]  # the caller cannot pick it


def test_prepare_says_what_the_confirm_must_show(desk):
    conn, _transport = desk(NO_POSITION)
    confirm = _prepare(conn)
    # 3 x 56c = $1.68; worst-case taker fee 0.07 x 3 x 0.56 x 0.44 = $0.051744, rounded up = $0.06
    assert {key: confirm[key] for key in ("ticker", "side", "price_cents", "count", "contract_cents", "fee_cents",
                                          "total_cents")} == {
        "ticker": TICKER, "side": "yes", "price_cents": 56, "count": 3, "contract_cents": 168, "fee_cents": 6,
        "total_cents": 174}
    assert (confirm["order_cap_cents"], confirm["daily_cap_cents"]) == (500, 800)
    assert (confirm["spent_today_cents"], confirm["remaining_today_cents"], confirm["remaining_after_cents"]) == (
        0, 800, 626)
    assert confirm["environment"] == "production"
    assert confirm["expires_at"] == (T0 + timedelta(seconds=live.CONFIRM_SECONDS)).isoformat()
    assert confirm["warnings"] == [] and confirm["netting"]["nets_against_held"] is False
    assert "outside this desk" in confirm["counted"]


def test_prepare_answers_exactly_the_fields_a_confirm_shows(desk):
    """Moved down from the route test: the desk's ticket routes refuse in this build (no Send screen), so the shape of
    a prepared confirm is held at the connector."""
    conn, _transport = desk(NO_POSITION)
    confirm = _prepare(conn)
    assert set(confirm) == {"client_order_id", "ticker", "side", "price_cents", "count", "environment",
                            "prepared_at", "expires_at", "action", "contract_cents", "fee_cents", "total_cents",
                            "order_cap_cents", "daily_cap_cents", "spent_today_cents", "remaining_today_cents",
                            "remaining_after_cents", "netting", "warnings", "counted", "fee_basis", "terms_digest"}


def test_send_uses_the_confirms_own_id_and_stored_terms_once(desk):
    conn, transport = desk(NO_POSITION, created(client_order_id="ignored"))
    confirm = _prepare(conn)
    result = conn.send_prepared(confirm["client_order_id"], confirm["terms_digest"])
    assert result["state"] == "accepted" and result["client_order_id"] == confirm["client_order_id"]
    (post,) = transport.posts()
    body = json.loads(post["body"])
    assert body["client_order_id"] == confirm["client_order_id"]
    assert (body["ticker"], body["side"], body["count"], body["price"]) == (TICKER, "bid", "3", "0.56")


def test_a_double_click_on_one_confirm_sends_once(desk):
    conn, transport = desk(NO_POSITION, created())
    confirm = _prepare(conn)
    conn.send_prepared(confirm["client_order_id"], confirm["terms_digest"])
    with pytest.raises(KalshiError) as exc:
        conn.send_prepared(confirm["client_order_id"], confirm["terms_digest"])
    assert exc.value.status == 409 and "already sent once" in str(exc.value)
    assert len(transport.posts()) == 1


def test_a_restarted_desk_still_sends_a_confirm_at_most_once(desk):
    conn, _transport = desk(NO_POSITION, TimeoutError("timed out"))
    confirm = _prepare(conn)
    assert conn.send_prepared(confirm["client_order_id"], confirm["terms_digest"])["state"] == "unknown"
    again, again_transport = desk()  # a new connector: what a restarted desk builds
    with pytest.raises(KalshiError) as exc:
        again.send_prepared(confirm["client_order_id"], confirm["terms_digest"])
    assert exc.value.status == 409
    assert again_transport.calls == []


def test_an_id_the_desk_never_prepared_sends_nothing(desk):
    conn, transport = desk()
    with pytest.raises(KalshiError) as exc:
        conn.send_prepared("made-up-by-a-client", "0" * 64)
    assert exc.value.status == 404
    assert transport.calls == [] and conn.journal_rows() == []


def test_an_expired_confirm_sends_nothing(desk):
    conn, transport = desk(NO_POSITION)
    confirm = _prepare(conn)
    desk.state["now"] = T0 + timedelta(seconds=live.CONFIRM_SECONDS + 1)
    with pytest.raises(KalshiError) as exc:
        conn.send_prepared(confirm["client_order_id"], confirm["terms_digest"])
    assert exc.value.status == 410 and "Nothing was sent" in str(exc.value)
    assert transport.posts() == [] and conn.journal_rows() == []


def test_prepare_refuses_when_live_orders_are_off_and_stores_no_confirm(desk):
    conn, transport = desk(cfg={"kalshi": {**LIVE_ON["kalshi"], "live_orders_enabled": False}})
    with pytest.raises(KalshiError) as exc:
        _prepare(conn)
    assert exc.value.status == 403
    assert transport.calls == []
    assert not (desk.root / "kalshi_desk" / "live" / "confirms.json").exists()


def test_prepare_refuses_an_order_over_the_per_order_cap(desk):
    conn, transport = desk()
    with pytest.raises(KalshiError) as exc:
        _prepare(conn, price=55, count=9)  # $4.95 + $0.16 fee = $5.11 > $5
    assert exc.value.status == 403 and "$5.11" in str(exc.value)
    assert transport.calls == []


def test_the_switch_turned_off_after_prepare_stops_the_send(desk):
    conn, transport = desk(NO_POSITION)
    confirm = _prepare(conn)
    desk.set_config({"kalshi": {**LIVE_ON["kalshi"], "live_orders_enabled": False}})
    with pytest.raises(KalshiError) as exc:
        conn.send_prepared(confirm["client_order_id"], confirm["terms_digest"])
    assert exc.value.status == 403
    assert transport.posts() == []


# ---------------------------------------------------------------- the terms the person saw (JocastaNu round 4, P2)

CONFIRMS = ("kalshi_desk", "live", "confirms.json")


def test_prepare_answers_a_digest_of_exactly_the_terms_shown(desk):
    conn, _transport = desk(NO_POSITION, NO_POSITION)
    first, second = _prepare(conn), _prepare(conn, price=57)
    for confirm in (first, second):
        assert re.fullmatch(r"[0-9a-f]{64}", confirm["terms_digest"])
    assert first["terms_digest"] != second["terms_digest"]


@pytest.mark.parametrize("field,value", [("price_cents", 99), ("side", "no"), ("count", 1), ("ticker", "KXOTHER-1"),
                                         ("expires_at", "2099-01-01T00:00:00+00:00")])
def test_a_confirm_changed_on_disk_after_prepare_sends_nothing(desk, field, value):
    """confirms.json is a plain file any process of this user can edit; the click carries the digest of what the
    person saw, so an edited record is refused instead of sent."""
    conn, transport = desk(NO_POSITION, created())
    confirm = _prepare(conn)
    path = desk.root.joinpath(*CONFIRMS)
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored[confirm["client_order_id"]][field] = value
    path.write_text(json.dumps(stored), encoding="utf-8")
    with pytest.raises(KalshiError) as exc:
        conn.send_prepared(confirm["client_order_id"], confirm["terms_digest"])
    assert exc.value.status == 409 and "changed" in str(exc.value) and "Nothing was sent" in str(exc.value)
    assert transport.posts() == [] and conn.journal_rows() == []


def test_a_digest_from_another_confirm_sends_nothing(desk):
    conn, transport = desk(NO_POSITION, NO_POSITION, created())
    first, second = _prepare(conn), _prepare(conn, price=57)
    with pytest.raises(KalshiError) as exc:
        conn.send_prepared(first["client_order_id"], second["terms_digest"])
    assert exc.value.status == 409
    assert transport.posts() == []


@pytest.mark.parametrize("digest", [None, "", "abc", "0" * 63, "G" * 64, "0" * 64 + "\n", 12])
def test_a_digest_that_is_not_one_is_refused(desk, digest):
    conn, transport = desk(NO_POSITION)
    confirm = _prepare(conn)
    with pytest.raises(KalshiError) as exc:
        conn.send_prepared(confirm["client_order_id"], digest)
    assert exc.value.status == 400
    assert transport.posts() == []


# ---------------------------------------------------------------- netting

def test_a_no_buy_against_held_yes_warns_that_it_nets(desk):
    conn, transport = desk(held("5.00"))
    confirm = _prepare(conn, side="no", price=40, count=3)
    assert confirm["netting"] == {"held_side": "yes", "held_count": "5.00", "netting_enabled": True,
                                  "nets_against_held": True, "read": True}
    (warning,) = confirm["warnings"]
    assert "NO buy" in warning and "nets against" in warning and "5 YES" in warning
    get = transport.calls[0]
    assert get["method"] == "GET" and "ticker=" + TICKER in get["url"]


def test_a_yes_buy_against_held_no_warns_too(desk):
    conn, _transport = desk(held("-2.00"))
    (warning,) = _prepare(conn, side="yes", price=40, count=1)["warnings"]
    assert "YES buy" in warning and "2 NO" in warning


def test_a_buy_on_the_side_already_held_does_not_warn(desk):
    conn, _transport = desk(held("4.00"))
    confirm = _prepare(conn, side="yes", price=40, count=1)
    assert confirm["warnings"] == [] and confirm["netting"]["nets_against_held"] is False


def test_netting_off_for_the_event_says_both_are_held(desk):
    conn, _transport = desk(held("5.00", netting_enabled=False))
    confirm = _prepare(conn, side="no", price=40, count=1)
    (warning,) = confirm["warnings"]
    assert "netting is off" in warning and confirm["netting"]["nets_against_held"] is False


def test_a_position_that_cannot_be_read_is_said_not_assumed(desk):
    conn, _transport = desk(TimeoutError("timed out"))
    confirm = _prepare(conn, side="no", price=40, count=1)
    assert confirm["netting"]["read"] is False and confirm["netting"]["nets_against_held"] is None
    (warning,) = confirm["warnings"]
    assert "could not read" in warning


@pytest.mark.parametrize("answer", [
    (200, {"market_positions": [{"ticker": TICKER, "netting_enabled": True}], "event_positions": [], "cursor": ""}),
    (200, {"market_positions": [{"ticker": TICKER, "position_fp": None, "netting_enabled": True}],
           "event_positions": [], "cursor": ""}),
    (200, {"market_positions": [{"ticker": TICKER, "position_fp": 5, "netting_enabled": True}],
           "event_positions": [], "cursor": ""}),
    (200, {"event_positions": [], "cursor": ""}),
    (200, {"market_positions": "none", "event_positions": [], "cursor": ""}),
], ids=["row-without-position_fp", "null-position_fp", "number-not-fixed-point-string", "no-market_positions",
        "market_positions-not-a-list"])
def test_a_position_answer_without_the_documented_fields_is_could_not_read_never_holds_nothing(desk, answer):
    """Kalshi's openapi.yaml (v3.39.0) MarketPosition requires ``position_fp`` (a signed fixed-point string) and
    ``netting_enabled`` (boolean); GetPositionsResponse requires ``market_positions``. An answer missing them is
    not "you hold nothing": the confirm says it could not read the position."""
    conn, _transport = desk(answer)
    confirm = _prepare(conn, side="no", price=40, count=1)
    assert confirm["netting"]["read"] is False and confirm["netting"]["nets_against_held"] is None
    (warning,) = confirm["warnings"]
    assert "could not read" in warning


def test_no_row_for_the_market_is_holds_nothing(desk):
    conn, _transport = desk(NO_POSITION)
    confirm = _prepare(conn, side="no", price=40, count=1)
    assert confirm["netting"]["read"] is True and confirm["netting"]["held_side"] is None
    assert confirm["warnings"] == []


# ---------------------------------------------------------------- ids are whole strings (fullmatch)

@pytest.mark.parametrize("cid", ["cid-1\n", "cid-1\r\n"])
def test_a_client_order_id_with_a_trailing_newline_is_refused(desk, cid):
    conn, transport = desk()
    with pytest.raises(KalshiError) as exc:
        conn.create_order(client_order_id=cid, ticker=TICKER, side="yes", price_cents=10, count=1)
    assert exc.value.status == 400
    assert transport.calls == []


def test_a_ticker_with_a_trailing_newline_is_refused(desk):
    conn, transport = desk()
    with pytest.raises(KalshiError):
        conn.create_order(client_order_id="cid-1", ticker=TICKER + "\n", side="yes", price_cents=10, count=1)
    with pytest.raises(KalshiError):
        conn.cancel_order("ord-1", TICKER + "\n")
    assert transport.calls == []


def test_an_order_id_with_a_trailing_newline_never_reaches_a_path(desk):
    conn, transport = desk()
    with pytest.raises(KalshiError) as exc:
        conn.cancel_order("abc\n", TICKER)
    assert exc.value.status == 400
    assert transport.calls == [] and conn.journal_rows() == []
