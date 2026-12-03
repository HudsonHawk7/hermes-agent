"""The paper portfolio at parity with Kalshi's own page: resting sells (take-profit), cancel and edit, one
``GET /portfolio`` shape with every summary number, the watchlist and what the feed reads for it, and search over all
of Kalshi's open markets.

Every price comes from a book; every read goes to a fake transport that records the URL; nothing reaches Kalshi.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError

import pytest

from plugins.kalshi_desk import paper, portfolio, search, watchlist
from plugins.kalshi_desk.errors import KalshiError
from plugins.kalshi_desk.feed import Feed
from plugins.kalshi_desk.markets import market_view
from plugins.kalshi_desk.public import PublicClient
from tests.plugins.kalshi_desk.test_kalshi_live_routes import PREFIX, api, fake_feed, kalshi_answer  # noqa: F401
from tests.plugins.kalshi_desk.test_kalshi_paper_any_series import Http, a_book, market_row, priced, split

A = "KXBTCD-26DEC0310-T52699.99"
B = "KXBTCD-26DEC0310-T52799.99"
T = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)  # 9:00 AM CT
OPEN_UNTIL = "2099-01-01T00:00:00Z"


def cfg_at(tmp_path, cash=100):
    return {"kalshi": {"paper_cash_usd": cash, "ledger_path": str(tmp_path / "kalshi" / "paper-ledger.json"),
                       "fee_rate": 0.07}}


def quote(ticker, yes_bid, no_ask_size="140.00"):
    """A book-priced row whose best YES bid is ``yes_bid`` (one dollar minus the NO ask), at ``no_ask_size``; the
    YES ask is two cents above it."""
    bid = float(yes_bid)
    return priced(market_row(ticker, yes_bid, f"{bid + 0.02:.4f}", f"{1 - bid - 0.02:.4f}", f"{1 - bid:.4f}",
                             no_ask_size_fp=no_ask_size, close_time=OPEN_UNTIL))


def bought(cfg, ticker=A, contracts=10, at=T):
    """10 YES bought from the book at 40c: cost $4.00, fee 0.07 x 10 x 0.4 x 0.6 = 16.8c, booked as 17c."""
    return paper.propose(cfg, ticker, "yes", "buy", 40, contracts, now=at,
                         book_reader=a_book(no_bids=[[60, "0.6000", 50.0]]))


def rows(cfg):
    return {row["id"]: row for row in paper.book(cfg)["placements"]}


def fill(at, contracts, cents, fee, dollars, size):
    return {"at": at.isoformat(), "contracts": contracts, "price_cents": cents, "fee_centicents": fee,
            "quote_source": "book", "dollars": dollars, "level_size": size}


# ---- resting sells -------------------------------------------------------------------------------------------------

def test_a_sell_rests_and_fills_at_the_book_bid_when_it_reaches_the_limit_not_before(tmp_path):
    cfg = cfg_at(tmp_path)
    buy = bought(cfg)
    sell = paper.propose(cfg, A, "yes", "sell", 60, 4, now=T, book_reader=a_book(yes_bids=[[55, "0.5500", 100.0]]))
    assert (sell["action"], sell["status"], sell["filled"], sell["reserved_cents"]) == ("sell", "open", 0, 0)

    paper.apply_quote(cfg, quote(A, "0.5900"), now=T)
    assert (rows(cfg)[sell["id"]]["status"], rows(cfg)[sell["id"]]["quote_cents"]) == ("open", 59)
    paper.apply_quote(cfg, market_view(market_row(A, "0.6500", "0.6700", "0.3300", "0.3500")), now=T)
    assert rows(cfg)[sell["id"]]["status"] == "open", "a listed bid never fills paper"

    later = T + timedelta(minutes=1)
    paper.apply_quote(cfg, quote(A, "0.6150"), now=later)
    sold, held = rows(cfg)[sell["id"]], rows(cfg)[buy["id"]]
    # 0.07 x 4 x 0.61 x 0.39 = 0.066612 dollars -> 667 centicents -> 7c
    assert sold["fills"] == [fill(later, 4, 61, 667, "0.6150", 140)]
    assert {key: sold[key] for key in ("status", "filled", "proceeds_cents", "fee_cents", "basis_cents",
                                        "basis_fee_cents", "pnl_cents")} == {
        "status": "sold", "filled": 4, "proceeds_cents": 244, "fee_cents": 7, "basis_cents": 160,
        "basis_fee_cents": 6, "pnl_cents": 244 - 7 - 160 - 6}
    assert (held["status"], held["sold"], paper.held_count(held), held["sold_cost_cents"]) == ("filled", 4, 6, 160)
    assert held["sales"] == [{"at": later.isoformat(), "contracts": 4, "price_cents": 61, "sell_id": sell["id"]}]


def test_a_ticket_sell_at_or_under_the_bid_fills_now_at_the_bid_rounded_down(tmp_path):
    cfg = cfg_at(tmp_path)
    bought(cfg)
    sell = paper.propose(cfg, A, "yes", "sell", 55, 10, now=T, book_reader=a_book(yes_bids=[[57, "0.5790", 10.0]]))
    # 0.07 x 10 x 0.57 x 0.43 = 0.17157 dollars -> 1716 centicents -> 18c
    assert sell["fills"] == [fill(T, 10, 57, 1716, "0.5790", 10.0)]
    assert (sell["status"], sell["proceeds_cents"], sell["pnl_cents"]) == ("sold", 570, 570 - 18 - 400 - 17)
    book = paper.book(cfg)
    assert [(row["id"], row["status"], row["outcome"]) for row in book["placements"]] == [
        ("paper-1", "closed", "sold"), ("paper-2", "sold", "sold")]
    assert book["summary"]["realized_cents"] == 135
    assert book["summary"]["cash_left_cents"] == 10000 - 400 - 17 - 18 + 570


def test_a_sell_larger_than_the_top_bid_waits_says_why_and_fills_whole_when_one_level_holds_it(tmp_path):
    cfg = cfg_at(tmp_path)
    bought(cfg)
    sell = paper.propose(cfg, A, "yes", "sell", 50, 10, now=T, book_reader=a_book(yes_bids=[[55, "0.5500", 6.0]]))
    waiting = "The YES bid reached 55¢ but the top level holds 6; this sell fills whole when one bid level holds all 10."
    assert (sell["status"], sell["filled"], sell["note"]) == ("open", 0, waiting)

    paper.apply_quote(cfg, quote(A, "0.5500", no_ask_size="9.00"), now=T)
    assert rows(cfg)[sell["id"]]["note"] == waiting.replace("holds 6", "holds 9")
    paper.apply_quote(cfg, quote(A, "0.4800", no_ask_size="90.00"), now=T)
    assert "note" not in rows(cfg)[sell["id"]], "the bid went under the limit: nothing to wait on"
    paper.apply_quote(cfg, quote(A, "0.5200", no_ask_size="12.00"), now=T)
    assert (rows(cfg)[sell["id"]]["status"], rows(cfg)[sell["id"]]["fills"][0]["contracts"]) == ("sold", 10)


def test_sells_are_bound_by_the_contracts_held_across_every_resting_sell_and_never_go_short(tmp_path):
    cfg = cfg_at(tmp_path)
    with pytest.raises(KalshiError) as nothing:
        paper.propose(cfg, A, "yes", "sell", 60, 1, now=T)
    assert (nothing.value.status, str(nothing.value)) == (
        409, f"No YES contracts are held on {A}, and the paper desk never sells short, so nothing was placed.")
    paper.propose(cfg, A, "yes", "buy", 30, 5, now=T)
    with pytest.raises(KalshiError):
        paper.propose(cfg, A, "yes", "sell", 60, 1, now=T)
    assert len(paper.book(cfg)["placements"]) == 1, "a resting buy holds nothing to sell"

    bought(cfg)
    paper.propose(cfg, A, "yes", "sell", 70, 4, now=T)
    paper.propose(cfg, A, "yes", "sell", 75, 5, now=T)
    with pytest.raises(KalshiError) as over:
        paper.propose(cfg, A, "yes", "sell", 80, 2, now=T)
    assert (over.value.status, str(over.value)) == (
        409, f"You hold 10 YES on {A} and resting sells already cover 9, so a new sell can be at most 1; nothing was "
             "placed.")
    with pytest.raises(KalshiError) as short:
        paper.propose(cfg, A, "no", "sell", 50, 1, now=T)
    assert str(short.value).startswith("No NO contracts are held")
    assert paper.propose(cfg, A, "yes", "sell", 80, 1, now=T)["status"] == "open"
    assert paper.position(paper.load_ledger(cfg["kalshi"]["ledger_path"]), A, "yes") == (10, 10)


def test_closing_a_position_cancels_its_resting_sells_with_the_reason(tmp_path):
    cfg = cfg_at(tmp_path)
    buy = bought(cfg)
    sell = paper.propose(cfg, A, "yes", "sell", 70, 4, now=T)
    http = Http(lambda url: {"market": market_row(A, "0.5000", "0.5200", "0.4800", "0.5000",
                                                  close_time="2099-01-01T00:00:00Z")})
    closed = paper.close(cfg, buy["id"], PublicClient(transport=http), now=T,
                         book_reader=a_book(yes_bids=[[50, "0.5000", 100.0]]))
    assert (closed["status"], closed["payout_cents"]) == ("closed", 500)
    after = rows(cfg)[sell["id"]]
    assert (after["status"], after["cancelled_contracts"], after["cancel_reason"]) == (
        "cancelled", 4, "the YES position it would sell was closed")


def test_a_settlement_cancels_resting_sells_and_pays_only_what_sells_left_held(tmp_path):
    cfg = cfg_at(tmp_path)
    buy = bought(cfg)
    first = paper.propose(cfg, A, "yes", "sell", 60, 4, now=T)
    paper.apply_quote(cfg, quote(A, "0.6000"), now=T)
    second = paper.propose(cfg, A, "yes", "sell", 90, 3, now=T)
    paper.settle(cfg, {"ticker": A, "result": "yes"}, now=T + timedelta(hours=1))
    book = rows(cfg)
    assert (book[second["id"]]["status"], book[second["id"]]["cancel_reason"]) == ("cancelled",
                                                                                   "the market settled YES")
    # the 6 still held pay $6.00; their cost is 400 - 160 and their buy fee 17 - 6
    assert (book[buy["id"]]["status"], book[buy["id"]]["payout_cents"], book[buy["id"]]["pnl_cents"]) == (
        "settled", 600, 600 - 240 - 11)
    # sold 4 at 60: 0.07 x 4 x 0.6 x 0.4 = 672 centicents -> 7c
    assert book[first["id"]]["pnl_cents"] == 240 - 7 - 160 - 6
    assert paper.book(cfg)["summary"]["realized_cents"] == 240 + 600 - 400 - 17 - 7


# ---- cancel and edit ------------------------------------------------------------------------------------------------

def reserved(cfg):
    return paper.book(cfg)["summary"]["reserved_cents"]


def test_cancel_one_order_or_every_order_on_a_market_frees_its_cash_and_says_why(tmp_path):
    cfg = cfg_at(tmp_path)
    five = paper.propose(cfg, A, "yes", "buy", 30, 5, now=T)   # 150 + 0.07 x 5 x 0.3 x 0.7 -> 735cc -> 8c
    three = paper.propose(cfg, A, "no", "buy", 20, 3, now=T)   # 60 + 0.07 x 3 x 0.2 x 0.8 -> 336cc -> 4c
    other = paper.propose(cfg, B, "yes", "buy", 10, 1, now=T)  # 10 + 0.07 x 0.1 x 0.9 -> 63cc -> 1c
    assert reserved(cfg) == 158 + 64 + 11

    answer = paper.cancel(cfg, row_id=five["id"], now=T)
    assert answer["cancelled"] == [five["id"]]
    assert (rows(cfg)[five["id"]]["status"], rows(cfg)[five["id"]]["cancel_reason"]) == ("cancelled", "cancelled by you")
    assert reserved(cfg) == 64 + 11
    with pytest.raises(KalshiError) as again:
        paper.cancel(cfg, row_id=five["id"], now=T)
    assert (again.value.status, str(again.value)) == (409, f"{five['id']} is not resting any more (cancelled); nothing "
                                                           "changed.")

    assert paper.cancel(cfg, ticker=A, now=T)["cancelled"] == [three["id"]]
    assert reserved(cfg) == 11
    assert rows(cfg)[other["id"]]["status"] == "open", "another market's order stays"
    with pytest.raises(KalshiError) as none:
        paper.cancel(cfg, ticker=A, now=T)
    assert str(none.value) == f"No paper order is resting on {A}; nothing was cancelled."
    with pytest.raises(KalshiError) as neither:
        paper.cancel(cfg, now=T)
    assert neither.value.status == 400
    assert paper.book(cfg)["summary"]["cash_left_cents"] == 10000 - 11


def test_cancelling_a_partly_filled_buy_keeps_what_it_holds(tmp_path):
    cfg = cfg_at(tmp_path)
    row = paper.propose(cfg, A, "yes", "buy", 50, 10, now=T)
    paper.apply_quote(cfg, priced(market_row(A, "0.4800", "0.5000", "0.5000", "0.5200", yes_ask_size_fp="4.00",
                                             close_time=OPEN_UNTIL)),
                      now=T)
    paper.cancel(cfg, row_id=row["id"], now=T)
    after = rows(cfg)[row["id"]]
    assert (after["status"], after["outcome"], after["filled"], after["cancelled_contracts"], after["reserved_cents"]) == (
        "filled", "partial", 4, 6, 0)
    assert paper.held_count(after) == 4


def test_edit_contracts_then_limit_re_holds_the_cash_each_time_and_logs_each_change(tmp_path):
    cfg = cfg_at(tmp_path)
    row = paper.propose(cfg, A, "yes", "buy", 30, 5, now=T)
    assert reserved(cfg) == 158
    paper.edit(cfg, row["id"], contracts=8, now=T)
    assert reserved(cfg) == 240 + 12   # 0.07 x 8 x 0.3 x 0.7 = 1176cc -> 12c
    paper.edit(cfg, row["id"], limit_cents=35, now=T + timedelta(seconds=1))
    assert reserved(cfg) == 280 + 13   # 0.07 x 8 x 0.35 x 0.65 = 1274cc -> 13c
    assert rows(cfg)[row["id"]]["edits"] == [
        {"at": T.isoformat(), "contracts": [5, 8], "limit_cents": [30, 30]},
        {"at": (T + timedelta(seconds=1)).isoformat(), "contracts": [8, 8], "limit_cents": [30, 35]}]
    with pytest.raises(KalshiError) as same:
        paper.edit(cfg, row["id"], contracts=8, limit_cents=35, now=T)
    assert str(same.value) == f"{row['id']} is already 8 at 35¢; nothing changed."


def test_an_edit_that_reaches_the_book_ask_fills_by_the_ticket_rule(tmp_path):
    cfg = cfg_at(tmp_path)
    row = paper.propose(cfg, A, "yes", "buy", 30, 8, now=T)
    with pytest.raises(KalshiError) as small:
        paper.edit(cfg, row["id"], limit_cents=34, now=T, book_reader=a_book(no_bids=[[67, "0.6700", 5.0]]))
    assert str(small.value) == ("The best YES offer is 5 contracts at 33¢; this edit would buy 8 now. Paper fills only "
                                "from the top of the book, so nothing changed.")
    assert rows(cfg)[row["id"]]["limit_cents"] == 30

    edited = paper.edit(cfg, row["id"], limit_cents=34, now=T, book_reader=a_book(no_bids=[[67, "0.6700", 20.0]]))
    # 0.07 x 8 x 0.33 x 0.67 = 0.123816 dollars -> 1239 centicents -> 13c
    assert edited["fills"] == [fill(T, 8, 33, 1239, "0.3300", 20.0)]
    assert (edited["status"], edited["cost_cents"], edited["fee_cents"], edited["reserved_cents"]) == (
        "filled", 264, 13, 0)
    assert reserved(cfg) == 0


def test_an_edit_the_free_cash_does_not_cover_is_refused_in_words_and_changes_nothing(tmp_path):
    cfg = cfg_at(tmp_path, cash=10)
    row = paper.propose(cfg, A, "yes", "buy", 30, 5, now=T)
    with pytest.raises(KalshiError) as refused:
        paper.edit(cfg, row["id"], contracts=40, now=T)
    # 40 x 30c + 0.07 x 40 x 0.3 x 0.7 (5880cc -> 59c)
    assert (refused.value.status, str(refused.value)) == (
        409, "Paper cash free is $10.00; this order would hold $12.59, so nothing changed.")
    assert (rows(cfg)[row["id"]]["contracts"], reserved(cfg)) == (5, 158)
    assert "edits" not in rows(cfg)[row["id"]]


def test_a_sell_edit_stays_within_what_is_held_and_one_that_reaches_the_bid_fills(tmp_path):
    cfg = cfg_at(tmp_path)
    bought(cfg)
    first = paper.propose(cfg, A, "yes", "sell", 70, 4, now=T)
    paper.propose(cfg, A, "yes", "sell", 75, 5, now=T)
    with pytest.raises(KalshiError) as over:
        paper.edit(cfg, first["id"], contracts=6, now=T)
    assert str(over.value) == (f"You hold 10 YES on {A} and other resting sells cover 5, so this sell can be at most "
                               "5; nothing changed.")
    done = paper.edit(cfg, first["id"], contracts=5, limit_cents=60, now=T,
                      book_reader=a_book(yes_bids=[[62, "0.6200", 50.0]]))
    assert (done["status"], done["fills"][0]["price_cents"], done["fills"][0]["contracts"]) == ("sold", 62, 5)


# ---- GET /portfolio: one shape, every number --------------------------------------------------------------------------

D1 = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)   # Dec 2, 9:00 AM CT
D2 = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)   # Dec 3, 9:00 AM CT


def ledger_of_two_days(cfg):
    bought(cfg, at=D1)                                         # cash 10000 - 400 - 17 = 9583
    paper.apply_quote(cfg, quote(A, "0.4500"), now=D1)         # marked 45: equity 9583 + 450 = 10033
    paper.apply_quote(cfg, quote(A, "0.5000"), now=D2)         # Dec 3's first write: its start is 10033
    paper.propose(cfg, B, "no", "buy", 30, 5, now=D2 + timedelta(hours=1), title="Bitcoin above $52,800?")
    paper.propose(cfg, A, "yes", "sell", 60, 4, now=D2 + timedelta(hours=1), title="Bitcoin above $52,700?")
    paper.apply_quote(cfg, quote(A, "0.6000"), now=D2 + timedelta(hours=2))  # the sell fills 4 at 60


def test_the_portfolio_shape_and_every_summary_number_against_a_hand_counted_ledger(tmp_path):
    cfg = cfg_at(tmp_path)
    ledger_of_two_days(cfg)
    at = D2 + timedelta(hours=3)
    shape = portfolio.build(cfg, now=at)

    assert set(shape) == {"mode", "source", "as_of_ms", "summary", "positions", "orders", "history", "notes"}
    assert (shape["mode"], shape["source"], shape["as_of_ms"]) == ("paper", "paper", round(at.timestamp() * 1000))
    # cash: 10000 - 400 bought - 17 fee - 7 sell fee + 240 sold - 158 held for the NO limit = 9658
    assert shape["summary"] == {
        "value_cents": 9658 + 158 + 360,
        "cash_cents": 9658,
        "positions_value_cents": 360,
        "reserved_cents": 158,
        "change_today_cents": 10176 - 10033,
        "change_today_pct": 1.43,
        "change_today_since": D2.isoformat(),
        "day_start_value_cents": 10033,
        "unrealized_cents": 120,
        "unrealized_pct": 50.0,
        "realized_cents": 240 - 7 - 160 - 6,
        "fees_paid_cents": 24,
        "starting_cash_cents": 10000,
        "before_fees": False,
    }
    [held] = shape["positions"]
    assert {key: held[key] for key in ("key", "ticker", "title", "side", "contracts", "cost_cents", "average_cents",
                                       "mark_cents", "mark_source", "value_cents", "unrealized_cents",
                                       "unrealized_pct", "day_start_mark_cents", "change_cents", "rows",
                                       "test_data")} == {
        "key": f"{A}:yes", "ticker": A, "title": "Bitcoin above $52,700?", "side": "yes", "contracts": 6,
        "cost_cents": 240, "average_cents": 40.0, "mark_cents": 60, "mark_source": "book", "value_cents": 360,
        "unrealized_cents": 120, "unrealized_pct": 50.0, "day_start_mark_cents": 45, "change_cents": 15,
        "rows": ["paper-1"], "test_data": False}
    [order] = shape["orders"]
    assert order == {
        "id": "paper-2", "ticker": B, "title": "Bitcoin above $52,800?", "action": "buy", "side": "no", "filled": 0,
        "contracts": 5, "limit_cents": 30, "current_cents": None, "current_kind": "ask", "current_source": None,
        "cash_held_cents": 158, "fees_cents": 0, "placed_at": (D2 + timedelta(hours=1)).isoformat(),
        "expires": {"kind": "market_close", "at": None}, "note": None, "edits": 0, "test_data": False}
    assert [(item["kind"], item["order_id"], item["contracts"], item["price_cents"], item["fee_cents"],
             item["pnl_cents"]) for item in shape["history"]] == [
        ("sell", "paper-3", 4, 60, 7, 67),
        ("fill", "paper-1", 10, 40, 17, None)]
    assert shape["notes"] == []


def test_the_portfolio_marks_to_the_feeds_fresh_book_and_says_so(tmp_path):
    cfg = cfg_at(tmp_path)
    ledger_of_two_days(cfg)
    books = {A: {"ticker": A, "ts_ms": 0, "yes_bids": [[63, "0.6390", 30.0]], "no_bids": [[35, "0.3500", 9.0]]},
             B: {"ticker": B, "ts_ms": 0, "yes_bids": [[70, "0.7000", 4.0]], "no_bids": []}}
    shape = portfolio.build(cfg, now=D2 + timedelta(hours=3), books=books.get)
    [held] = shape["positions"]
    assert (held["mark_cents"], held["mark_source"], held["value_cents"], held["change_cents"]) == (63, "book", 378, 18)
    assert shape["summary"]["positions_value_cents"] == 378
    [order] = shape["orders"]
    assert (order["current_cents"], order["current_kind"], order["current_source"]) == (30, "ask", "book")


def test_change_today_is_measured_from_the_days_first_write_and_none_before_it(tmp_path):
    cfg = cfg_at(tmp_path)
    bought(cfg, at=D1)
    paper.apply_quote(cfg, quote(A, "0.4500"), now=D1)
    first_day = portfolio.build(cfg, now=D1 + timedelta(hours=1))["summary"]
    assert (first_day["day_start_value_cents"], first_day["change_today_cents"], first_day["change_today_since"]) == (
        10000, 33, D1.isoformat())

    # Dec 3 before anything is written: no change today is invented
    morning = portfolio.build(cfg, now=datetime(2026, 12, 3, 6, 5, tzinfo=UTC))
    assert (morning["summary"]["change_today_cents"], morning["summary"]["change_today_pct"]) == (None, None)
    assert morning["notes"] == ["Nothing has been booked today yet, so there is no change today to show."]

    # the day turns at local midnight: 11:59 PM CT on Dec 2 is still Dec 2
    paper.apply_quote(cfg, quote(A, "0.4600"), now=datetime(2026, 12, 3, 5, 59, tzinfo=UTC))
    assert "2026-12-03" not in paper.load_ledger(cfg["kalshi"]["ledger_path"])["days"]
    paper.apply_quote(cfg, quote(A, "0.4800"), now=datetime(2026, 12, 3, 6, 1, tzinfo=UTC))
    day = paper.load_ledger(cfg["kalshi"]["ledger_path"])["days"]["2026-12-03"]
    assert (day["start_equity_cents"], day["start_marks"]) == (9583 + 460, {f"{A}:yes": 46})
    later = portfolio.build(cfg, now=datetime(2026, 12, 3, 7, 0, tzinfo=UTC))["summary"]
    assert (later["change_today_cents"], later["change_today_pct"]) == (20, round(20 * 100 / 10043, 2))


def test_history_lists_cancels_edits_expiries_and_closes_newest_first(tmp_path):
    cfg = cfg_at(tmp_path)
    buy = bought(cfg)
    resting = paper.propose(cfg, B, "yes", "buy", 20, 2, now=T + timedelta(minutes=1),
                            market_close="2026-12-03T16:00:00Z")
    paper.edit(cfg, resting["id"], limit_cents=21, now=T + timedelta(minutes=2))
    other = paper.propose(cfg, B, "no", "buy", 20, 1, now=T + timedelta(minutes=3))
    paper.cancel(cfg, row_id=other["id"], now=T + timedelta(minutes=4))
    paper.expire_at_close(cfg, [], now=datetime(2026, 12, 3, 16, 0, 1, tzinfo=UTC))
    http = Http(lambda url: {"market": market_row(A, "0.5000", "0.5200", "0.4800", "0.5000",
                                                  close_time="2099-01-01T00:00:00Z")})
    paper.close(cfg, buy["id"], PublicClient(transport=http), now=datetime(2026, 12, 3, 16, 5, tzinfo=UTC),
                book_reader=a_book(yes_bids=[[50, "0.5000", 100.0]]))
    history = portfolio.build(cfg, now=datetime(2026, 12, 3, 16, 6, tzinfo=UTC))["history"]
    assert [(item["kind"], item["order_id"]) for item in history] == [
        ("close", buy["id"]), ("expire", resting["id"]), ("cancel", other["id"]), ("edit", resting["id"]),
        ("fill", buy["id"])]
    assert history[1]["reason"] == "unfilled size died at close"
    assert history[2]["reason"] == "cancelled by you"
    assert history[3]["edit"]["limit_cents"] == [20, 21]
    # 10 sold at 50: 0.07 x 10 x 0.25 = 1750cc -> 18c; P&L 500 - 400 - (17 + 18)
    assert (history[0]["contracts"], history[0]["price_cents"], history[0]["pnl_cents"]) == (10, 50, 65)


# ---- the watchlist ------------------------------------------------------------------------------------------------

class Writer:
    def __init__(self, cfg):
        self.cfg, self.writes = cfg, []

    def __call__(self, name, text):
        self.writes.append((name, text))
        self.cfg.setdefault("kalshi", {})[name.split(".", 1)[1]] = json.loads(text)


def test_the_watchlist_pins_newest_first_unpins_dedupes_and_holds_at_most_30():
    cfg = {}
    writer = Writer(cfg)
    assert watchlist.view(cfg) == {"tickers": [], "max": 30, "setting": "kalshi.watchlist", "error": None}
    assert watchlist.change(cfg, {"ticker": A, "pinned": True}, writer) == {"tickers": [A], "written": [
        "kalshi.watchlist"]}
    watchlist.change(cfg, {"ticker": B, "pinned": True}, writer)
    assert writer.writes[-1] == ("kalshi.watchlist", json.dumps([B, A]))
    assert watchlist.change(cfg, {"ticker": B, "pinned": True}, writer)["written"] == [], "already first: no write"
    assert watchlist.change(cfg, {"ticker": A, "pinned": True}, writer)["tickers"] == [A, B], "pinned again moves up"
    assert watchlist.change(cfg, {"ticker": A, "pinned": False}, writer)["tickers"] == [B]
    assert len(writer.writes) == 4

    full = {"kalshi": {"watchlist": [f"KXT-{n}" for n in range(30)] + ["KXT-3"]}}
    assert watchlist.read(full) == ([f"KXT-{n}" for n in range(30)], None), "a repeat is dropped"
    with pytest.raises(KalshiError) as capped:
        watchlist.change(full, {"ticker": A, "pinned": True}, Writer(full))
    assert (capped.value.status, str(capped.value)) == (
        409, f"The watchlist holds at most 30 markets; remove one before pinning {A}.")
    assert watchlist.read({"kalshi": {"watchlist": "KXT-1"}})[1] == (
        "kalshi.watchlist is set but is not a list of tickers; no market is pinned until it is.")
    with pytest.raises(KalshiError) as locked:
        watchlist.change({}, {"ticker": A, "pinned": True}, None)
    assert locked.value.status == 409
    with pytest.raises(KalshiError):
        watchlist.change({}, {"ticker": "../portfolio", "pinned": True}, writer)


def test_the_feed_quotes_every_pinned_market_and_books_them_after_positions_and_the_selected_one():
    feed = Feed(http_get=lambda url, timeout: "{}", ws_connect=lambda url: None, clock=lambda: 0.0,
                sleeper=lambda seconds: False, thread_factory=lambda target, name: None)
    pins = [f"KXPIN-{n}" for n in range(6)]
    feed.set_pinned(pins + ["KXPIN-0"])
    tickers, books = feed.plan("SEL-1", ["ROW-1"], ["HELD-1", "HELD-2", "SEL-1"])
    assert tickers == ["ROW-1", *pins]
    assert books == ["HELD-1", "HELD-2", "SEL-1", "KXPIN-0", "KXPIN-1", "KXPIN-2", "KXPIN-3", "KXPIN-4"], \
        "positions, then the selected market, then pins by recency, 8 at most"
    tickers, books = feed.plan("KXPIN-2", [], [])
    assert "KXPIN-2" not in tickers, "the selected market is asked for as the ticker, not again"
    assert books[:2] == ["KXPIN-0", "KXPIN-1"]


def test_live_asks_for_the_pinned_markets_the_snapshot_read_from_the_setting(api, monkeypatch):  # noqa: F811
    module, client = api
    feed, _clock, http, _threads, _dials = fake_feed(module, monkeypatch, kalshi_answer)
    monkeypatch.setattr(module, "config_reader", lambda: {"kalshi": {"watchlist": [B]}})
    monkeypatch.setattr(module, "public_client", lambda: PublicClient(transport=Http(kalshi_answer)))
    monkeypatch.setattr(module._part("desk"), "snapshot", lambda cfg, **kw: {"watchlist": None})
    assert client.get(PREFIX + "/snapshot").status_code == 200

    def no_config():
        raise AssertionError("/live read config")

    monkeypatch.setattr(module, "config_reader", no_config)
    assert client.get(PREFIX + "/live", params={"ticker": A}).status_code == 200
    feed.read_quotes_once()
    feed.read_book_once()
    body = client.get(PREFIX + "/live", params={"ticker": A}).json()
    assert sorted(body["markets"]) == sorted([A, B])
    assert sorted(body["books"]) == [B]


def test_the_watchlist_route_writes_through_hermes_and_tells_the_feed(api, monkeypatch):  # noqa: F811
    module, client = api
    feed, *_rest = fake_feed(module, monkeypatch, kalshi_answer)
    cfg = {}
    writer = Writer(cfg)
    monkeypatch.setattr(module, "settings_writers", lambda: (writer, None))
    monkeypatch.setattr(module, "config_reader", lambda: cfg)
    answer = client.post(PREFIX + "/watchlist", json={"ticker": A, "pinned": True})
    assert (answer.status_code, answer.json()) == (200, {"tickers": [A], "written": ["kalshi.watchlist"]})
    assert feed.plan(None, [], [])[0] == [A]
    refused = client.post(PREFIX + "/watchlist", json={"ticker": A, "pinned": "yes"})
    assert (refused.status_code, refused.json()["detail"]) == (400, "pinned must be true or false.")


# ---- the paper routes -----------------------------------------------------------------------------------------------

def test_sell_cancel_edit_and_portfolio_through_the_routes(api, monkeypatch, tmp_path):  # noqa: F811
    module, client = api
    cfg = cfg_at(tmp_path)
    monkeypatch.setattr(module, "config_reader", lambda: cfg)
    feed, *_rest = fake_feed(module, monkeypatch, kalshi_answer)
    reads = Http(lambda url: {"orderbook_fp": {"yes_dollars": [["0.4500", "100.00"]],
                                               "no_dollars": [["0.6000", "100.00"]]}})
    monkeypatch.setattr(module, "public_client", lambda: PublicClient(transport=reads))
    body = {"ticker": A, "side": "yes", "action": "buy", "limit_cents": 40, "contracts": 10, "title": "Bitcoin up?"}
    assert client.post(PREFIX + "/paper", json=body).json()["placement"]["status"] == "filled"
    sell = client.post(PREFIX + "/paper", json=dict(body, action="sell", limit_cents=70, contracts=4)).json()
    assert (sell["placement"]["action"], sell["placement"]["status"]) == ("sell", "open")
    edited = client.post(PREFIX + "/paper/edit", json={"id": sell["placement"]["id"], "limit_cents": 72})
    assert (edited.status_code, edited.json()["placement"]["limit_cents"]) == (200, 72)
    shape = client.get(PREFIX + "/portfolio").json()
    assert [(order["id"], order["action"], order["limit_cents"], order["current_cents"], order["current_source"])
            for order in shape["orders"]] == [("paper-2", "sell", 72, None, None)]
    assert shape["positions"][0]["title"] == "Bitcoin up?"
    cancelled = client.post(PREFIX + "/paper/cancel", json={"ticker": A})
    assert (cancelled.status_code, cancelled.json()["cancelled"]) == (200, ["paper-2"])
    gone = client.post(PREFIX + "/paper/cancel", json={"id": "paper-2"})
    assert (gone.status_code, gone.json()["detail"]) == (409, "paper-2 is not resting any more (cancelled); nothing "
                                                              "changed.")
    short = client.post(PREFIX + "/paper", json=dict(body, side="no", action="sell", contracts=1))
    assert short.status_code == 409
    assert [split(url)[0] for url in reads.urls] == [f"/markets/{A}/orderbook"] * 4


# ---- search all of Kalshi -------------------------------------------------------------------------------------------

def event(n, title, markets, sub_title=""):
    return {"event_ticker": f"KXEV-{n}", "series_ticker": "KXEV", "title": title, "sub_title": sub_title,
            "markets": markets}


def nested(ticker, yes_sub_title, close="2026-12-31T17:00:00Z", status="active"):
    return {"ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "status": status, "result": "",
            "yes_sub_title": yes_sub_title, "close_time": close, "market_type": "binary",
            "yes_bid_dollars": "0.4100", "yes_ask_dollars": "0.4300", "no_bid_dollars": "0.5700",
            "no_ask_dollars": "0.5900", "previous_yes_bid_dollars": "0.3500"}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def pages(*bodies):
    def answer(url):
        path, query = split(url)
        assert path == "/events"
        assert (query["status"], query["with_nested_markets"], query["limit"]) == ("open", "true", "200")
        return bodies[int(query.get("cursor", "0"))]
    return answer


def test_search_follows_the_cursor_shows_each_outcome_as_a_row_and_reads_kalshi_again_only_after_5_minutes():
    election = event(1, "Who will win the Mayor race?", [nested("KXEV-1-ADA", "Ada Lovelace"),
                                                          nested("KXEV-1-BOB", "Bob Smith"),
                                                          nested("KXEV-1-OLD", "Old name", status="closed")])
    weather = event(2, "Highest temperature in Austin", [nested("KXEV-2-T80", "80° or above",
                                                                close="2026-12-04T23:00:00Z")])
    http = Http(pages({"events": [election] + [event(10 + n, "Filler", []) for n in range(199)], "cursor": "1"},
                      {"events": [weather], "cursor": ""}))
    clock = Clock()
    index = search.SearchIndex(clock=clock)
    client = PublicClient(transport=http)

    found = index.search(client, "  MAYOR   race ")
    assert [split(url)[1].get("cursor") for url in http.urls] == [None, "1"]
    assert (found["query"], found["total"], found["shown"], found["events_indexed"], found["notes"]) == (
        "mayor race", 2, 2, 201, [])
    first = found["results"][0]
    assert (first["ticker"], first["event_title"], first["yes_sub_title"], first["yes_ask_cents"],
            first["previous_yes_bid_dollars"], first["quote_source"]) == (
        "KXEV-1-ADA", "Who will win the Mayor race?", "Ada Lovelace", 43, "0.3500", "list")
    assert "_words" not in first
    assert index.search(client, "austin")["results"][0]["ticker"] == "KXEV-2-T80"
    assert len(http.urls) == 2, "searched from memory"
    clock.now += search.INDEX_SECONDS
    index.search(client, "austin")
    assert len(http.urls) == 4, "read again after 5 minutes"


def test_search_shows_at_most_25_soonest_close_first_and_says_when_kalshi_lists_more_than_it_reads(monkeypatch):
    monkeypatch.setattr(search, "MAX_PAGES", 1)
    markets = [nested(f"KXEV-1-M{n:02d}", f"Outcome {n}", close=f"2026-12-{10 + n % 20:02d}T17:00:00Z")
               for n in range(30)]
    http = Http(pages({"events": [event(1, "Big ladder", markets)] + [event(2 + n, "Filler", []) for n in range(199)],
                       "cursor": "1"}))
    found = search.SearchIndex(clock=Clock()).search(PublicClient(transport=http), "ladder")
    assert (found["total"], found["shown"], len(found["results"])) == (30, 25, 25)
    closes = [row["close_time"] for row in found["results"]]
    assert closes == sorted(closes)
    assert found["notes"] == ["Kalshi lists more than 200 open events; the desk searches the first 200."]


@pytest.mark.parametrize(("text", "said"), [
    ("a", "Type at least 2 characters to search Kalshi."),
    ("x" * 81, "A search is at most 80 characters."),
    (None, "Type at least 2 characters to search Kalshi."),
])
def test_search_cleans_the_query_and_refuses_one_too_short_or_long_without_reading(text, said):
    http = Http(lambda url: AssertionError("no read for a refused query"))
    with pytest.raises(KalshiError) as refused:
        search.SearchIndex(clock=Clock()).search(PublicClient(transport=http), text)
    assert (refused.value.status, str(refused.value)) == (400, said)
    assert http.urls == []


def test_a_429_is_said_in_words_and_kalshi_is_not_asked_again_for_30_seconds():
    http = Http(lambda url: HTTPError(url, 429, "Too Many Requests", None, None))
    clock = Clock()
    index = search.SearchIndex(clock=clock)
    client = PublicClient(transport=http)
    for _ in range(3):
        with pytest.raises(KalshiError) as busy:
            index.search(client, "mayor")
        assert (busy.value.status, str(busy.value)) == (
            503, "Kalshi is turning reads away right now (429); search again in a minute.")
    assert len(http.urls) == 1
    clock.now += search.RETRY_SECONDS
    with pytest.raises(KalshiError):
        index.search(client, "mayor")
    assert len(http.urls) == 2


def test_a_page_that_fails_after_one_loaded_keeps_what_loaded_and_says_so():
    first = {"events": [event(1, "Who will win the Mayor race?", [nested("KXEV-1-ADA", "Ada")])]
             + [event(2 + n, "Filler", []) for n in range(199)], "cursor": "1"}

    def answer(url):
        return first if "cursor" not in split(url)[1] else HTTPError(url, 500, "Server Error", None, None)

    found = search.SearchIndex(clock=Clock()).search(PublicClient(transport=Http(answer)), "mayor")
    assert found["results"][0]["ticker"] == "KXEV-1-ADA"
    assert found["notes"] == [
        "Kalshi's list of open events could not be read (public read failed: HTTP Error 500: Server Error). "
        "Searching the 200 events that loaded.",
        "Kalshi lists more than 200 open events; the desk searches the first 200."]


def test_the_search_route_answers_in_the_same_shape_and_errors_in_words(api, monkeypatch):  # noqa: F811
    module, client = api
    monkeypatch.setattr(module._part("search"), "_SHARED", module._part("search").SearchIndex(clock=Clock()))
    http = Http(pages({"events": [event(1, "Mayor race", [nested("KXEV-1-ADA", "Ada")])], "cursor": ""}))
    monkeypatch.setattr(module, "public_client", lambda: module._part("public").PublicClient(transport=http))
    answer = client.get(PREFIX + "/markets/search", params={"q": "mayor"})
    assert (answer.status_code, [row["ticker"] for row in answer.json()["results"]]) == (200, ["KXEV-1-ADA"])
    short = client.get(PREFIX + "/markets/search", params={"q": "m"})
    assert (short.status_code, short.json()["detail"]) == (400, "Type at least 2 characters to search Kalshi.")
