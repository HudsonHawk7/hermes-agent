"""The paper book on any Kalshi series, and fills that are never better than the real price.

Kalshi quotes tenths of a cent under 10c and over 90c ("0.9290"); the paper book keeps whole cents, so a buy pays
the ask rounded up and a close gets the bid rounded down. Rows on tickers outside the desk's own KXBTC15M lists
are read with one batched ``GET /markets?tickers=...`` per snapshot and get fills, marks and settlement like any
other row. Every read goes to a fake transport that records the URL; nothing here reaches Kalshi or Coinbase.
"""
from __future__ import annotations

import errno
import json
import os
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlsplit

import pytest

from pm.filesystem import lock_path, unlock_fd
from plugins.kalshi_desk import desk, money, paper
from plugins.kalshi_desk.errors import KalshiError
from plugins.kalshi_desk.markets import market_view, quote_from_book
from plugins.kalshi_desk.public import PublicClient

T = datetime(2026, 12, 3, 14, 30, tzinfo=UTC)
SPOT_URL = "https://api.coinbase.com/v2/prices/BTC-USD/spot"
HOURLY = "KXBTCD-26DEC0310-T52699.99"
WINDOW = "KXBTC15M-26DEC031845-45"


class Http:
    def __init__(self, answer):
        self.answer, self.urls = answer, []

    def __call__(self, url, timeout):
        self.urls.append(url)
        result = self.answer(url)
        if isinstance(result, BaseException):
            raise result
        return json.dumps(result)


def split(url):
    parts = urlsplit(url)
    return parts.path.removeprefix("/trade-api/v2"), dict(parse_qsl(parts.query))


def market_row(ticker, yes_bid, yes_ask, no_bid, no_ask, **extra):
    row = {
        "ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "title": "Bitcoin above the line?",
        "status": "active", "result": "", "floor_strike": 52699.99, "cap_strike": None, "strike_type": "greater",
        "open_time": "2026-12-03T14:00:00Z", "close_time": "2026-12-03T15:00:00Z",
        "yes_bid_dollars": yes_bid, "yes_ask_dollars": yes_ask, "no_bid_dollars": no_bid, "no_ask_dollars": no_ask,
        "last_price_dollars": yes_bid, "volume_fp": "1200.00", "yes_bid_size_fp": "140.00",
        "yes_ask_size_fp": "75.00", "no_bid_size_fp": "75.00", "no_ask_size_fp": "140.00",
    }
    row.update(extra)
    return row


def book_for(row, ts_ms=0):
    """The order book a listed row describes: a YES ask is one dollar minus the best NO bid, so each side's bid is
    the other side's ask turned over, at that ask's size. An ask of 0 or 1 (or none) is an empty side."""
    view = market_view(row)

    def bids(other):
        ask = view.get(f"{other}_ask_dollars")
        if ask is None or not 0 < Decimal(ask) < 1:
            return []
        dollars = str((Decimal(1) - Decimal(ask)).quantize(Decimal("0.0001")))
        return [[money.dollars_to_cents_down(dollars), dollars, float(view.get(f"{other}_ask_size") or 0)]]

    return {"ticker": view["ticker"], "ts_ms": ts_ms, "yes_bids": bids("no"), "no_bids": bids("yes")}


def priced(row):
    """A market row as the feed gives it when it holds a fresh book: priced from the book."""
    return quote_from_book(market_view(row), book_for(row))


def fill(at, contracts, cents, fee, dollars, size):
    return {"at": at.isoformat(), "contracts": contracts, "price_cents": cents, "fee_centicents": fee,
            "quote_source": "book", "dollars": dollars, "level_size": size}


def book_answer(book_row, market=None):
    """``GET /markets/{t}`` answers ``market`` (the book row when None); ``GET /markets/{t}/orderbook`` its book."""
    def answer(url):
        path, _query = split(url)
        if path.endswith("/orderbook"):
            book = book_for(book_row)
            return {"orderbook_fp": {"yes_dollars": [level[1:] for level in book["yes_bids"]],
                                     "no_dollars": [level[1:] for level in book["no_bids"]]}}
        return {"market": market or book_row}
    return answer


def paper_cfg(tmp_path):
    return {"kalshi": {"paper_cash_usd": 100, "ledger_path": str(tmp_path / "kalshi" / "paper-ledger.json"),
                       "fee_rate": 0.07}}


WINDOW_ROW = market_row(WINDOW, "0.5200", "0.5400", "0.4600", "0.4800", floor_strike=53000.0,
                        open_time="2026-12-03T18:30:00Z", close_time="2026-12-03T18:45:00Z")


def desk_answer(state):
    """The snapshot's reads: spot, the desk's own KXBTC15M lists, the window's bars, and the held batch."""
    def answer(url):
        path, query = split(url)
        if url == SPOT_URL:
            return {"data": {"amount": "53056.10"}}
        if path == "/markets" and query.get("series_ticker") == "KXBTC15M":
            return {"markets": [WINDOW_ROW] if query.get("status") == "open" else []}
        if path == f"/series/KXBTC15M/markets/{WINDOW}/candlesticks":
            return {"candlesticks": []}
        if path == "/markets" and "tickers" in query:
            held = state["held"]
            return held(url) if callable(held) else {"markets": [held]}
        return AssertionError(f"unexpected read {url}")
    return answer


def held_reads(urls):
    return [split(url) for url in urls if "tickers" in split(url)[1]]


# ---- whole cents -------------------------------------------------------------------------------------------------

def test_whole_cent_helpers_round_a_buy_up_and_a_sale_down():
    assert (money.dollars_to_cents_up("0.9290"), money.dollars_to_cents_down("0.9290")) == (93, 92)
    assert (money.dollars_to_cents_up("0.0420"), money.dollars_to_cents_down("0.0420")) == (5, 4)
    assert (money.dollars_to_cents_up("0.5200"), money.dollars_to_cents_down("0.5200")) == (52, 52)
    assert money.dollars_to_cents_up(None) is None and money.dollars_to_cents_down("") is None
    with pytest.raises(ValueError):
        money.dollars_to_cents_up("a lot")


def test_a_paper_buy_never_fills_better_than_the_real_ask(tmp_path):
    cfg = paper_cfg(tmp_path)
    four = paper.propose(cfg, HOURLY, "yes", "buy", 4, 1, now=T)
    five = paper.propose(cfg, HOURLY, "yes", "buy", 5, 1, now=T)
    view = priced(market_row(HOURLY, "0.0390", "0.0420", "0.9580", "0.9610"))
    assert (view["yes_ask_cents"], view["yes_bid_cents"]) == (5, 3), "the row shows the price the book fills at"

    paper.apply_quote(cfg, view, now=T)
    rows = {row["id"]: row for row in paper.book(cfg)["placements"]}
    assert (rows[four["id"]]["status"], rows[four["id"]]["filled"], rows[four["id"]]["fills"]) == ("open", 0, [])
    assert (rows[four["id"]]["mark_cents"], rows[four["id"]]["mark_source"]) == (3, "book")
    assert rows[five["id"]]["status"] == "filled"
    assert rows[five["id"]]["fills"] == [fill(T, 1, 5, 34, "0.0420", 75)]
    assert (rows[five["id"]]["quote_source"], rows[five["id"]]["fill_dollars"], rows[five["id"]]["fill_level_size"]) == (
        "book", "0.0420", 75)
    assert rows[five["id"]]["cost_cents"] == 5


def test_close_sells_at_the_book_bid_rounded_down_not_the_listed_bid(tmp_path):
    cfg = paper_cfg(tmp_path)
    row = paper.propose(cfg, HOURLY, "yes", "buy", 92, 2, now=T)
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.9000", "0.9100", "0.0900", "0.1000")), now=T)
    # Kalshi lists the YES bid at 0.9900; the book's best YES bid is 0.9290
    listed = market_row(HOURLY, "0.9900", "0.9950", "0.0050", "0.0100")
    http = Http(book_answer(market_row(HOURLY, "0.9290", "0.9310", "0.0690", "0.0710"), market=listed))

    closed = paper.close(cfg, row["id"], PublicClient(transport=http), now=T)

    assert [split(url) for url in http.urls] == [(f"/markets/{HOURLY}", {}),
                                                 (f"/markets/{HOURLY}/orderbook", {"depth": "5"})]
    assert closed["fills"] == [fill(T, 2, 91, 115, "0.9100", 75)]
    assert closed["close"] == fill(T, 2, 92, 104, "0.9290", 140)
    assert (closed["mark_cents"], closed["mark_source"]) == (92, "book")
    assert (closed["cost_cents"], closed["payout_cents"], closed["fee_cents"], closed["pnl_cents"]) == (182, 184, 3, -1)


def test_close_prices_from_the_book_reader_it_is_given(tmp_path):
    cfg = paper_cfg(tmp_path)
    row = paper.propose(cfg, HOURLY, "yes", "buy", 50, 3, now=T)
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.4000", "0.4500", "0.5500", "0.6000")), now=T)
    http = Http(lambda url: {"market": market_row(HOURLY, "0.4000", "0.4500", "0.5500", "0.6000")})
    asked = []

    def reader(ticker):
        asked.append(ticker)
        return {"ticker": ticker, "ts_ms": 0, "yes_bids": [[47, "0.4710", 3.0]], "no_bids": []}

    closed = paper.close(cfg, row["id"], PublicClient(transport=http), now=T, book_reader=reader, test_data=True)
    assert asked == [HOURLY]
    assert [split(url)[0] for url in http.urls] == [f"/markets/{HOURLY}"], "the market is read for its status only"
    assert (closed["close"]["price_cents"], closed["close"]["dollars"], closed["test_data"]) == (47, "0.4710", True)


@pytest.mark.parametrize(("yes_bids", "refusal"), [
    ([], "No YES buy offers in the book right now; nothing was sold."),
    ([[60, "0.6000", 2.0]], "The best YES bid is 2 contracts at 60¢; this position holds 3, and Close sells all of it "
                            "from the top of the book, so nothing was sold."),
])
def test_close_is_refused_in_words_when_the_book_bid_is_empty_or_smaller_than_the_position(tmp_path, yes_bids,
                                                                                            refusal):
    cfg = paper_cfg(tmp_path)
    row = paper.propose(cfg, HOURLY, "yes", "buy", 50, 3, now=T)
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.4000", "0.4500", "0.5500", "0.6000")), now=T)
    http = Http(lambda url: {"market": market_row(HOURLY, "0.4000", "0.4500", "0.5500", "0.6000")})
    before = paper.book(cfg)["placements"][0]
    with pytest.raises(KalshiError) as refused:
        paper.close(cfg, row["id"], PublicClient(transport=http), now=T,
                    book_reader=lambda ticker: {"ticker": ticker, "ts_ms": 0, "yes_bids": yes_bids, "no_bids": []})
    assert (refused.value.status, str(refused.value)) == (409, refusal)
    assert paper.book(cfg)["placements"][0] == before


# ---- a buy from the ticket fills at the book ask, now --------------------------------------------------------------

def a_book(yes_bids=(), no_bids=()):
    return lambda ticker: {"ticker": ticker, "ts_ms": 0, "yes_bids": [list(level) for level in yes_bids],
                           "no_bids": [list(level) for level in no_bids]}


def test_a_ticket_buy_fills_at_the_book_ask_not_a_listed_ask_10_cents_away(tmp_path):
    cfg = paper_cfg(tmp_path)
    # Kalshi might list the YES ask at 0.4400; the book's best NO bid is 0.4580, so the YES ask is 0.5420 -> 55c
    row = paper.propose(cfg, HOURLY, "yes", "buy", 60, 4, now=T, book_reader=a_book(no_bids=[[45, "0.4580", 6.5]]))
    assert (row["status"], row["outcome"], row["filled"], row["cost_cents"], row["reserved_cents"]) == (
        "filled", "filled", 4, 220, 0)
    assert row["fills"] == [fill(T, 4, 55, row["fee_centicents"], "0.5420", 6.5)]
    assert (row["quote_source"], row["fill_dollars"], row["fill_level_size"]) == ("book", "0.5420", 6.5)
    assert "test_data" not in row
    assert [(item["id"], item["status"]) for item in paper.book(cfg)["placements"]] == [(row["id"], "filled")]


def test_a_ticket_buy_under_the_book_ask_rests_and_fills_later_only_from_a_book(tmp_path):
    cfg = paper_cfg(tmp_path)
    row = paper.propose(cfg, HOURLY, "yes", "buy", 50, 2, now=T, book_reader=a_book(no_bids=[[45, "0.4500", 10.0]]))
    assert (row["status"], row["filled"], row["fills"]) == ("open", 0, [])
    paper.apply_quote(cfg, market_view(market_row(HOURLY, "0.4800", "0.4900", "0.5100", "0.5200")), now=T)
    assert paper.book(cfg)["placements"][0]["filled"] == 0, "a listed ask at 49 never fills paper"
    assert paper.book(cfg)["placements"][0]["mark_source"] == "list"
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.4800", "0.4900", "0.5100", "0.5200")), now=T)
    assert paper.book(cfg)["placements"][0]["filled"] == 2


@pytest.mark.parametrize(("book", "refusal"), [
    (a_book(yes_bids=[[40, "0.4000", 9.0]]), "No YES sell offers in the book right now; nothing filled."),
    (a_book(no_bids=[[45, "0.4580", 3.0]]), "The best YES offer is 3 contracts at 55¢; this order is for 4. Paper "
                                            "fills only from the top of the book, so nothing filled."),
    (a_book(no_bids=[[0, "0.0050", 50.0]]), "The YES ask in the book is $0.9950; paper buys in whole cents from 1¢ "
                                            "to 99¢, so nothing filled."),
])
def test_a_ticket_buy_is_refused_in_a_sentence_and_nothing_is_written(tmp_path, book, refusal):
    cfg = paper_cfg(tmp_path)
    with pytest.raises(KalshiError) as refused:
        paper.propose(cfg, HOURLY, "yes", "buy", 60, 4, now=T, book_reader=book)
    assert (refused.value.status, str(refused.value)) == (409, refusal)
    assert not ledger_file(cfg).exists()


def test_a_ticket_buy_whose_book_cannot_be_read_fills_nothing(tmp_path):
    cfg = paper_cfg(tmp_path)

    def down(ticker):
        raise KalshiError(502, f"The order book for {ticker} could not be read (timed out); nothing filled.")

    with pytest.raises(KalshiError) as refused:
        paper.propose(cfg, HOURLY, "yes", "buy", 60, 1, now=T, book_reader=down)
    assert str(refused.value).endswith("nothing filled.")
    assert not ledger_file(cfg).exists()


def test_a_fill_made_while_reading_test_data_says_so_on_the_ledger_row(tmp_path):
    cfg = paper_cfg(tmp_path)
    row = paper.propose(cfg, HOURLY, "no", "buy", 60, 1, now=T, book_reader=a_book(yes_bids=[[45, "0.4500", 9.0]]),
                        test_data=True)
    assert (row["test_data"], row["fills"][0]["price_cents"]) == (True, 55)
    resting = paper.propose(cfg, HOURLY, "yes", "buy", 50, 1, now=T)
    paper.apply_quotes(cfg, [priced(market_row(HOURLY, "0.4800", "0.4900", "0.5100", "0.5200"))], now=T,
                       test_data=True)
    held = {item["id"]: item for item in paper.book(cfg)["placements"]}
    assert (held[resting["id"]]["filled"], held[resting["id"]]["test_data"]) == (1, True)


def test_market_view_carries_the_strike_type_and_the_cap():
    view = market_view(market_row("KXBTC-26DEC0310-B52625", "0.2100", "0.2300", "0.7700", "0.7900",
                                  floor_strike=52500, cap_strike=52749.99, strike_type="between"))
    assert (view["line"], view["cap"], view["strike_type"]) == (52500, 52749.99, "between")
    plain = market_view({"ticker": WINDOW})
    assert (plain["line"], plain["cap"], plain["strike_type"]) == (None, None, None)


# ---- any series --------------------------------------------------------------------------------------------------

def test_a_paper_row_on_an_hourly_ticker_fills_marks_and_settles_from_one_batched_read(tmp_path):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, "yes", "buy", 50, 2, now=T, market_open="2026-12-03T14:00:00Z",
                  market_close="2026-12-03T15:00:00Z")
    state = {"held": market_row(HOURLY, "0.4790", "0.4810", "0.5190", "0.5210")}
    http = Http(desk_answer(state))
    client = PublicClient(transport=http)

    def books(ticker):
        return book_for(state["held"]) if ticker == HOURLY else None

    shot = desk.snapshot(cfg, client=client, now=T, owner="default", books=books)
    assert shot["paper_error"] is None
    assert held_reads(http.urls) == [("/markets", {"tickers": HOURLY})]
    assert not [url for url in http.urls if split(url)[0] == f"/markets/{HOURLY}"], "no per-ticker read"
    row = shot["paper"]["placements"][0]
    assert {key: row[key] for key in ("status", "outcome", "filled", "cost_cents", "fee_centicents", "fee_cents",
                                       "reserved_cents", "mark_cents", "mark_source", "unrealized_cents")} == {
        "status": "filled", "outcome": "filled", "filled": 2, "cost_cents": 98, "fee_centicents": 350,
        "fee_cents": 4, "reserved_cents": 0, "mark_cents": 47, "mark_source": "book", "unrealized_cents": -4}
    assert row["fills"] == [fill(T, 2, 49, 350, "0.4810", 75)]

    state["held"] = market_row(HOURLY, "0.6000", "0.6100", "0.3900", "0.4000")
    later = desk.snapshot(cfg, client=client, now=T + timedelta(minutes=1), owner="default", books=books)
    row = later["paper"]["placements"][0]
    assert (row["status"], row["mark_cents"], row["unrealized_cents"]) == ("filled", 60, 22), \
        "a filled position keeps marking to the live bid"
    assert len(row["fills"]) == 1
    assert later["paper"]["summary"]["open_cents"] == 22

    settled_at = datetime(2026, 12, 3, 15, 5, tzinfo=UTC)
    state["held"] = market_row(HOURLY, "0.0000", "0.0000", "0.0000", "0.0000", status="finalized", result="yes")
    final = desk.snapshot(cfg, client=client, now=settled_at, owner="default", books=books)
    assert final["paper_activity"] == {"settled": [HOURLY], "waiting": [], "errors": []}
    row = final["paper"]["placements"][0]
    assert {key: row[key] for key in ("status", "outcome", "result", "payout_cents", "pnl_cents", "settled_at")} == {
        "status": "settled", "outcome": "filled", "result": "yes", "payout_cents": 200, "pnl_cents": 98,
        "settled_at": settled_at.isoformat()}
    assert final["paper"]["summary"]["realized_cents"] == 98
    assert len(held_reads(http.urls)) == 3

    desk.snapshot(cfg, client=client, now=settled_at + timedelta(minutes=1), owner="default")
    assert len(held_reads(http.urls)) == 3, "nothing held, nothing batched"


def test_a_failed_held_markets_read_is_a_sentence_and_the_row_waits_untouched(tmp_path):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, "yes", "buy", 50, 2, now=T, market_close="2026-12-03T15:00:00Z")
    state = {"held": lambda url: HTTPError(url, 429, "Too Many Requests", None, None)}
    http = Http(desk_answer(state))

    shot = desk.snapshot(cfg, client=PublicClient(transport=http), now=T, owner="default")

    assert shot["paper_error"] == ("The held markets could not be read: batch 1 of 1: public read failed: "
                                   "HTTP Error 429: Too Many Requests.")
    row = shot["paper"]["placements"][0]
    assert (row["status"], row["filled"], "mark_cents" in row) == ("open", 0, False)
    assert shot["paper_activity"] == {"settled": [], "waiting": [], "errors": []}
    assert not [url for url in http.urls if split(url)[0] == f"/markets/{HOURLY}"]


def test_the_snapshot_names_its_owner_and_the_default_poll():
    http = Http(desk_answer({"held": None}))
    shot = desk.snapshot({}, client=PublicClient(transport=http), now=T)
    assert (shot["owner"], shot["poll_default_seconds"], shot["poll_seconds"]) == ("default", 10, None)
    assert desk.snapshot({}, client=PublicClient(transport=http), now=T, owner="second")["owner"] == "second"
    assert held_reads(http.urls) == [], "no ledger yet: no held batch"
    assert not (Path(paper.ledger_path({}))).exists(), "opening the desk writes no ledger"


def test_a_failed_held_batch_is_named_and_the_batches_that_loaded_still_fill_and_mark(tmp_path):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, "yes", "buy", 50, 1, now=T, market_close="2026-12-03T15:00:00Z")
    path = cfg["kalshi"]["ledger_path"]
    ledger = paper.load_ledger(path)
    template = ledger["placements"][0]
    tickers = [f"KXBTCD-26DEC0310-T{50000 + n}.99" for n in range(250)]
    ledger["placements"] = [dict(template, id=f"paper-{n + 1}", ticker=name, fills=[])
                            for n, name in enumerate(tickers)]
    paper.save_ledger(path, ledger)

    def held(url):
        names = split(url)[1]["tickers"].split(",")
        if tickers[100] in names:
            return HTTPError(url, 429, "Too Many Requests", None, None)
        return {"markets": [market_row(name, "0.3800", "0.4000", "0.6000", "0.6200") for name in names]}

    http = Http(desk_answer({"held": held}))
    shot = desk.snapshot(cfg, client=PublicClient(transport=http), now=T, owner="default",
                         books=lambda name: book_for(market_row(name, "0.3800", "0.4000", "0.6000", "0.6200")))

    assert [len(query["tickers"].split(",")) for _path, query in held_reads(http.urls)] == [100, 100, 50]
    assert shot["paper_error"] == ("The held markets could not be read: batch 2 of 3: public read failed: "
                                   "HTTP Error 429: Too Many Requests.")
    rows = {row["ticker"]: row for row in shot["paper"]["placements"]}
    loaded = tickers[:100] + tickers[200:]
    assert {(rows[name]["status"], rows[name]["filled"], rows[name]["mark_cents"]) for name in loaded} == {
        ("filled", 1, 38)}
    assert {(rows[name]["status"], rows[name]["filled"], "mark_cents" in rows[name]) for name in tickers[100:200]} == {
        ("open", 0, False)}


# ---- fills and marks that are never better than real ---------------------------------------------------------------

def test_a_market_rows_cents_round_an_ask_up_and_a_bid_down_the_same_as_the_paper_book():
    view = market_view({"ticker": HOURLY, "yes_bid_dollars": "0.9290", "yes_ask_dollars": "0.0420",
                        "no_bid_dollars": "0.9580", "no_ask_dollars": "0.0710", "last_price_dollars": "0.0450"})
    assert (view["yes_ask_cents"], view["yes_bid_cents"], view["no_ask_cents"], view["no_bid_cents"]) == (5, 92, 8, 95)
    assert view["last_cents"] == 5, "the last trade is not a price anyone fills at: half-up"
    for side in ("yes", "no"):
        for kind in ("bid", "ask"):
            assert paper._quote_cents(view, side, kind) == view[f"{side}_{kind}_cents"]


def test_a_partial_fill_does_not_take_the_same_displayed_size_again_on_the_next_read(tmp_path):
    cfg = paper_cfg(tmp_path)
    row = paper.propose(cfg, HOURLY, "yes", "buy", 50, 50, now=T)

    def quote(ask, size):
        return priced(market_row(HOURLY, "0.3800", ask, "0.5600", "0.6200", yes_ask_size_fp=size))

    for _ in range(5):
        paper.apply_quote(cfg, quote("0.4200", "10.00"), now=T)
    held = paper.book(cfg)["placements"][0]
    assert (held["id"], held["status"], held["filled"], len(held["fills"])) == (row["id"], "open", 10, 1)

    paper.apply_quote(cfg, quote("0.4200", "20.00"), now=T)
    assert paper.book(cfg)["placements"][0]["filled"] == 20, "only the 10 added at that price are new"
    paper.apply_quote(cfg, quote("0.4200", "4.00"), now=T)
    paper.apply_quote(cfg, quote("0.4200", "9.00"), now=T)
    assert paper.book(cfg)["placements"][0]["filled"] == 25, "others took 16; the 5 that came back are new"
    paper.apply_quote(cfg, quote("0.4100", "5.00"), now=T)
    fills = paper.book(cfg)["placements"][0]["fills"]
    assert [(fill["contracts"], fill["price_cents"]) for fill in fills] == [(10, 42), (10, 42), (5, 42), (5, 41)]


def test_open_pnl_is_the_mark_times_the_contracts_less_the_exact_cost(tmp_path):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, "yes", "buy", 10, 2, now=T)
    for ask in ("0.0500", "0.0600"):
        paper.apply_quote(cfg, priced(market_row(HOURLY, "0.0300", ask, "0.9000", "0.9700",
                                                 yes_ask_size_fp="1.00")), now=T)
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.0800", "0.0900", "0.9000", "0.9200")), now=T)
    shot = paper.book(cfg)
    row = shot["placements"][0]
    assert (row["filled"], row["cost_cents"], row["mark_cents"], row["unrealized_cents"]) == (2, 11, 8, 5)
    assert shot["summary"]["open_cents"] == shot["summary"]["open_value_cents"] - row["cost_cents"] == 5


@pytest.mark.parametrize("side", ["yes", "no"])
@pytest.mark.parametrize("ask", ["0.0000", "1.0000", None, "0.0000 without a size"])
def test_an_empty_ask_never_fills_a_resting_limit(tmp_path, side, ask):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, side, "buy", 50, 1, now=T)
    dollars = None if ask is None else ask.split()[0]
    extra = {f"{side}_ask_dollars": dollars, f"{side}_ask_size_fp": "10.00"}
    if ask and "without" in ask:
        extra.pop(f"{side}_ask_size_fp")
    row = market_row(HOURLY, "0.4000", "0.4200", "0.5600", "0.5800", **extra)
    if ask and "without" in ask:
        row.pop(f"{side}_ask_size_fp")
    paper.apply_quote(cfg, market_view(row), now=T)
    held = paper.book(cfg)["placements"][0]
    assert (held["status"], held["filled"], held["fills"], held["cost_cents"]) == ("open", 0, [], 0)


def test_an_empty_bid_marks_none_not_zero(tmp_path):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, "yes", "buy", 50, 1, now=T)
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.3800", "0.4000", "0.6000", "0.6200")), now=T)
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.0000", "0.4000", "0.6000", "1.0000")), now=T)
    held = paper.book(cfg)["placements"][0]
    assert (held["status"], held["mark_cents"], held["unrealized_cents"]) == ("filled", None, None)
    assert paper.book(cfg)["summary"]["open_value_cents"] == 0


@pytest.mark.parametrize("side", ["yes", "no"])
def test_a_book_with_the_other_side_empty_never_fills_a_resting_limit(tmp_path, side):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, side, "buy", 50, 1, now=T)
    other = "no" if side == "yes" else "yes"
    book = {"ticker": HOURLY, "ts_ms": 0, f"{side}_bids": [[30, "0.3000", 10.0]], f"{other}_bids": []}
    paper.apply_quote(cfg, quote_from_book(market_view(market_row(HOURLY, "0.3000", "0.4000", "0.6000", "0.7000")),
                                           book), now=T)
    held = paper.book(cfg)["placements"][0]
    assert (held["status"], held["filled"], held["fills"], held["mark_cents"]) == ("open", 0, [], 30)


def test_a_quote_from_a_market_kalshi_no_longer_trades_neither_fills_nor_marks(tmp_path):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, "yes", "buy", 50, 1, now=T)
    past_close = market_row(HOURLY, "0.2400", "0.2500", "0.7500", "0.7600")
    paper.apply_quote(cfg, market_view(past_close), now=datetime(2026, 12, 3, 15, 1, tzinfo=UTC))
    paper.apply_quote(cfg, market_view(market_row(HOURLY, "0.2400", "0.2500", "0.7500", "0.7600", status="closed",
                                                  close_time="2026-12-03T16:00:00Z")), now=T)
    paper.apply_quotes(cfg, [market_view(past_close)], now=datetime(2026, 12, 3, 15, 1, tzinfo=UTC))
    held = paper.book(cfg)["placements"][0]
    assert (held["status"], held["filled"], held["fills"], "mark_cents" in held) == ("open", 0, [], False)


def test_a_market_past_its_close_with_no_result_neither_fills_nor_marks_and_waits(tmp_path):
    cfg = paper_cfg(tmp_path)
    close = "2026-12-03T15:00:00Z"
    held = paper.propose(cfg, HOURLY, "yes", "buy", 50, 1, now=T, market_close=close)
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.4300", "0.4500", "0.5500", "0.5700")), now=T)
    resting = paper.propose(cfg, HOURLY, "yes", "buy", 30, 1, now=T, market_close=close)
    state = {"held": market_row(HOURLY, "0.2400", "0.2500", "0.7500", "0.7600")}

    shot = desk.snapshot(cfg, client=PublicClient(transport=Http(desk_answer(state))),
                         now=datetime(2026, 12, 3, 15, 1, tzinfo=UTC), owner="default")

    rows = {row["id"]: row for row in shot["paper"]["placements"]}
    assert (rows[resting["id"]]["status"], rows[resting["id"]]["filled"], rows[resting["id"]]["fills"],
            "mark_cents" in rows[resting["id"]]) == ("expired", 0, [], False)
    assert (rows[held["id"]]["mark_cents"], rows[held["id"]]["unrealized_cents"]) == (43, -2), "the frozen bid is no mark"
    assert shot["paper_activity"] == {"settled": [], "waiting": [HOURLY], "errors": []}


# ---- the ledger: one writer at a time, written whole, only when something changed -----------------------------------

def ledger_file(cfg):
    return Path(cfg["kalshi"]["ledger_path"])


def test_a_read_that_changes_no_row_never_writes_the_ledger(tmp_path, monkeypatch):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, "yes", "buy", 50, 2, now=T, market_close="2026-12-03T15:00:00Z")
    state = {"held": market_row(HOURLY, "0.4790", "0.4810", "0.5190", "0.5210")}
    client = PublicClient(transport=Http(desk_answer(state)))

    def books(ticker):
        return book_for(state["held"]) if ticker == HOURLY else None

    desk.snapshot(cfg, client=client, now=T, owner="default", books=books)
    before = ledger_file(cfg).read_bytes()
    writes = []
    real_save = paper.save_ledger
    monkeypatch.setattr(paper, "save_ledger", lambda path, ledger: (writes.append(path), real_save(path, ledger)))

    desk.snapshot(cfg, client=client, now=T + timedelta(minutes=1), owner="default", books=books)
    assert writes == [], "a held, filled row read at the same bid is not rewritten"
    assert ledger_file(cfg).read_bytes() == before

    state["held"] = market_row(HOURLY, "0.5000", "0.5200", "0.4800", "0.5000")
    desk.snapshot(cfg, client=client, now=T + timedelta(minutes=2), owner="default", books=books)
    assert len(writes) == 1, "a moved bid is one write for the whole read"
    assert paper.book(cfg)["placements"][0]["mark_cents"] == 50


def test_the_ledger_is_swapped_in_whole_and_a_failed_swap_keeps_the_old_one(tmp_path, monkeypatch):
    target = tmp_path / "kalshi" / "paper-ledger.json"
    first = paper.empty_ledger()
    paper.save_ledger(str(target), first)
    assert target.read_bytes() == json.dumps(first, indent=2).encode("utf-8"), "the same JSON the desk always wrote"

    second = dict(first, placements=[{"id": "paper-1", "ticker": HOURLY}])
    real_replace = os.replace
    swaps = []

    def watched(source, destination):
        swaps.append((json.loads(Path(source).read_text(encoding="utf-8")), Path(destination).read_bytes()))
        real_replace(source, destination)

    monkeypatch.setattr(os, "replace", watched)
    paper.save_ledger(str(target), second)
    assert swaps == [(second, json.dumps(first, indent=2).encode("utf-8"))], \
        "the new ledger was whole before the swap and the old one untouched until it"
    assert json.loads(target.read_text(encoding="utf-8")) == second

    def refused(source, destination):
        raise OSError(errno.EIO, "the disk said no")

    monkeypatch.setattr(os, "replace", refused)
    with pytest.raises(OSError):
        paper.save_ledger(str(target), paper.empty_ledger())
    assert json.loads(target.read_text(encoding="utf-8")) == second
    assert [item.name for item in target.parent.iterdir()] == ["paper-ledger.json"], "no temp file left behind"


def test_a_close_that_lands_while_a_read_marks_the_book_is_never_lost(tmp_path, monkeypatch):
    cfg = paper_cfg(tmp_path)
    row = paper.propose(cfg, HOURLY, "yes", "buy", 50, 2, now=T)
    paper.apply_quote(cfg, priced(market_row(HOURLY, "0.4000", "0.4500", "0.5500", "0.6000")), now=T)
    real_lock, real_load = paper.ledger_lock, paper.load_ledger
    marking, close_done = threading.Event(), threading.Event()
    order, failures = [], []

    @contextmanager
    def watched_lock(path):
        name = threading.current_thread().name
        order.append(f"{name} asks")
        with real_lock(path):
            order.append(f"{name} holds")
            yield

    def slow_load(path):
        ledger = real_load(path)
        if threading.current_thread().name == "marks" and not marking.is_set():
            marking.set()
            # a close that the lock does not keep out finishes inside this pause and is then written over
            close_done.wait(0.5)
        return ledger

    monkeypatch.setattr(paper, "ledger_lock", watched_lock)
    monkeypatch.setattr(paper, "load_ledger", slow_load)
    later = T + timedelta(seconds=1)
    client = PublicClient(transport=Http(book_answer(market_row(HOURLY, "0.4600", "0.4800", "0.5200", "0.5400"))))

    def worker(name, work, done=None):
        def run():
            try:
                work()
            except BaseException as exc:
                failures.append((name, exc))
            finally:
                if done is not None:
                    done.set()
        return threading.Thread(target=run, name=name)

    marks = worker("marks", lambda: paper.apply_quote(
        cfg, priced(market_row(HOURLY, "0.4200", "0.4400", "0.5600", "0.5800")), now=later))
    closer = worker("close", lambda: paper.close(cfg, row["id"], client, now=later), done=close_done)
    marks.start()
    assert marking.wait(5)
    closer.start()
    marks.join(10)
    closer.join(10)

    assert failures == []
    assert order == ["marks asks", "marks holds", "close asks", "close holds"]
    book = paper.book(cfg)
    final = book["placements"][0]
    assert final["status"] == "closed", "the read's stale copy was written over the close"
    assert (final["close"]["price_cents"], final["payout_cents"], final["mark_cents"]) == (46, 92, 46)
    assert book["days"]["2026-12-03"]["closed"] == 1


def test_a_ledger_held_elsewhere_past_the_wait_is_a_named_refusal_and_nothing_is_written(tmp_path, monkeypatch):
    cfg = paper_cfg(tmp_path)
    paper.propose(cfg, HOURLY, "yes", "buy", 50, 1, now=T, market_close="2026-12-03T15:00:00Z")
    before = ledger_file(cfg).read_bytes()
    monkeypatch.setattr(paper, "LEDGER_LOCK_SECONDS", 0.2)
    other = lock_path(Path(f"{ledger_file(cfg)}.lock"), timeout=1)
    try:
        with pytest.raises(paper.LedgerBusy) as busy:
            paper.propose(cfg, HOURLY, "yes", "buy", 40, 1, now=T)
        state = {"held": market_row(HOURLY, "0.4300", "0.4500", "0.5500", "0.5700")}
        shot = desk.snapshot(cfg, client=PublicClient(transport=Http(desk_answer(state))), now=T, owner="default")
    finally:
        unlock_fd(other)
        os.close(other)
    refusal = ("the paper ledger is busy: paper-ledger.json.lock was not free within 0.2 s; nothing was written")
    assert (busy.value.status, str(busy.value)) == (503, refusal)
    assert ledger_file(cfg).read_bytes() == before
    assert shot["paper_error"] == refusal
    assert paper.propose(cfg, HOURLY, "yes", "buy", 40, 1, now=T)["id"] == "paper-2"


# ---- rows that cannot resolve ----------------------------------------------------------------------------------------

def test_propose_stores_a_clean_ticker_and_refuses_one_that_is_not_a_kalshi_ticker(tmp_path):
    cfg = paper_cfg(tmp_path)
    assert paper.propose(cfg, f"  {HOURLY} ", "yes", "buy", 50, 1, now=T)["ticker"] == HOURLY
    with pytest.raises(KalshiError) as bad:
        paper.propose(cfg, "KX/../portfolio", "yes", "buy", 50, 1, now=T)
    assert (bad.value.status, str(bad.value)) == (400, "ticker is not a Kalshi ticker: 'KX/../portfolio'")
    assert len(paper.book(cfg)["placements"]) == 1


def test_a_ticker_kalshi_does_not_know_is_asked_once_and_again_only_after_ten_minutes(tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "_NOT_FOUND", {})
    cfg = paper_cfg(tmp_path)
    gone = "KXBTCD-26DEC0110-T50000.00"
    paper.propose(cfg, gone, "yes", "buy", 50, 1, now=T)
    http = Http(lambda url: HTTPError(url, 404, "Not Found", None, None))
    client = PublicClient(transport=http)

    first = paper.settle_due(cfg, client, now=T)
    assert first["errors"] == [{"ticker": gone, "error": "public read failed: HTTP Error 404: Not Found"}]
    again = paper.settle_due(cfg, client, now=T + timedelta(minutes=9))
    assert len(http.urls) == 1, "not asked again inside ten minutes"
    assert again["errors"] == [{"ticker": gone, "error": f"Kalshi has no market {gone} (404); asked again after "
                                                         f"{(T + timedelta(minutes=10)).isoformat()}"}]
    paper.settle_due(cfg, client, now=T + timedelta(minutes=10))
    assert len(http.urls) == 2
