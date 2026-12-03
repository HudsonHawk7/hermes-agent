"""Honest fills: the four skip reasons, the shared size counter and its rotation, and resting sells."""
from decimal import Decimal

import pytest

from plugins.kalshi_desk.cup import engine, fills, windows
from plugins.kalshi_desk.cup.types import Known, Tick

D = Decimal
TICKER = "KXBTC15M-26DEC031500-00"
CLOSE_MS = windows.close_ms({"ticker": TICKER, "close_time": "2026-12-03T15:00:00Z"})
KNOWN = Known(rate=D("0.07"), last_result=None)


def tick(*, ts_ms=1_000, yes_ask="0.50", no_ask="0.51", yes_bid="0.49", no_bid="0.50", size="100",
         yes_ask_size=None, no_ask_size=None, yes_bid_size=None, no_bid_size=None, age=100, ticker=TICKER):
    def price(value):
        return None if value is None else D(value)

    def count(value):
        return D(size) if value is None else (None if value == "none" else D(value))

    return Tick(ts_ms=ts_ms, left_s=100.0, ticker=ticker, yes_bid=price(yes_bid), yes_ask=price(yes_ask),
                no_bid=price(no_bid), no_ask=price(no_ask), yes_bid_size=count(yes_bid_size),
                yes_ask_size=count(yes_ask_size), no_bid_size=count(no_bid_size), no_ask_size=count(no_ask_size),
                quote_age_ms=age, spot=None, spot_age_ms=None, line=None)


def buy(decision, contracts, t, side="yes", shared=None):
    return fills.taker_buy(D(decision), contracts, t, side, shared or fills.SharedSize())


# ---- taker buys: decide on t, fill on t+1 ----

def test_fills_at_the_next_ticks_ask_when_it_has_not_run():
    assert buy("0.50", 10, tick(yes_ask="0.51")) == (D("0.51"), None)
    assert buy("0.50", 10, tick(yes_ask="0.48", yes_bid="0.47")) == (D("0.48"), None)


def test_price_ran_is_more_than_one_cent_above_the_decision_ask():
    assert buy("0.50", 10, tick(yes_ask="0.52")) == (None, "price ran")
    assert buy("0.50", 10, tick(yes_ask="0.511")) == (None, "price ran")


def test_price_ran_on_tenths_of_a_cent():
    assert buy("0.905", 10, tick(yes_ask="0.915", yes_bid="0.90")) == (D("0.915"), None)
    assert buy("0.905", 10, tick(yes_ask="0.916", yes_bid="0.90")) == (None, "price ran")
    assert buy("0.051", 10, tick(no_ask="0.061", no_bid="0.05"), side="no") == (D("0.061"), None)


def test_stale_is_a_quote_older_than_2000_ms_or_of_unknown_age():
    assert buy("0.50", 10, tick(age=2001)) == (None, "stale")
    assert buy("0.50", 10, tick(age=None)) == (None, "stale")
    assert buy("0.50", 10, tick(age=2000)) == (D("0.50"), None)


@pytest.mark.parametrize("changes", [
    {"yes_ask": None},                       # no ask
    {"yes_ask": "1.00", "yes_bid": "0.99"},  # nobody selling
    {"yes_ask": "0", "yes_bid": None},       # no quote
    {"yes_ask": "0.50", "yes_bid": "0.50"},  # crossed
    {"yes_ask": "0.50", "yes_bid": "0.55"},  # crossed
])
def test_empty_book_skips(changes):
    assert buy("0.50", 10, tick(**changes)) == (None, "empty book")


def test_book_too_thin_when_the_top_size_is_under_the_contracts():
    assert buy("0.50", 10, tick(yes_ask_size="9", no_bid_size="9")) == (None, "book too thin")
    assert buy("0.50", 10, tick(yes_ask_size="none", no_bid_size="none")) == (None, "book too thin")
    assert buy("0.50", 10, tick(yes_ask_size="10", no_bid_size="10")) == (D("0.50"), None)


def test_a_disagreeing_snapshot_counts_the_smaller_size():
    assert buy("0.50", 10, tick(yes_ask_size="500", no_bid_size="9")) == (None, "book too thin")
    assert buy("0.50", 10, tick(yes_ask_size="500", no_bid_size="none")) == (D("0.50"), None)


def test_reasons_come_in_order_stale_then_empty_then_ran_then_thin():
    assert buy("0.50", 10, tick(age=5000, yes_ask=None)) == (None, "stale")
    assert buy("0.50", 10, tick(yes_ask=None, size="1")) == (None, "empty book")
    assert buy("0.50", 10, tick(yes_ask="0.60", size="1")) == (None, "price ran")


# ---- the shared counter ----

def test_one_counter_per_ticker_pool_and_tick():
    shared, t = fills.SharedSize(), tick(size="15")
    assert buy("0.50", 10, t, shared=shared) == (D("0.50"), None)
    assert buy("0.50", 10, t, shared=shared) == (None, "book too thin")
    assert buy("0.50", 5, t, shared=shared) == (D("0.50"), None)
    assert buy("0.50", 1, t, shared=shared) == (None, "book too thin")
    # the other pool and the next tick are untouched
    assert buy("0.51", 10, t, side="no", shared=shared) == (D("0.51"), None)
    assert buy("0.50", 10, tick(ts_ms=2_000, size="15"), shared=shared) == (D("0.50"), None)


def test_buying_yes_and_selling_no_draw_on_the_same_no_bids():
    shared, t = fills.SharedSize(), tick(size="15")
    assert shared.take(t, "buy", "yes", 10)
    assert not shared.take(t, "sell", "no", 10)
    assert shared.take(t, "sell", "yes", 15)
    assert not shared.take(t, "buy", "no", 1)


def test_debit_order_is_a_deterministic_rotation_of_the_sorted_ids():
    order = fills.debit_order("m15:20261203T1500Z", 1_796_000_000_000, ["c", "a", "b"])
    assert order == fills.debit_order("m15:20261203T1500Z", 1_796_000_000_000, ["b", "c", "a"])
    assert order in (["a", "b", "c"], ["b", "c", "a"], ["c", "a", "b"])
    firsts = {fills.debit_order("m15:20261203T1500Z", ts, ["a", "b", "c"])[0] for ts in range(0, 30_000, 1_000)}
    assert firsts == {"a", "b", "c"}
    with pytest.raises(ValueError, match="unique"):
        fills.debit_order("w", 1, ["a", "a"])


def _always_yes(rule_id):
    return {"schema": 1, "id": rule_id, "owner": "test", "control": True, "family": "m15",
            "entry": {"at": {"left_s": 20}, "side": "yes"}, "sizing": {"contracts": 10}}


def _two_strategies_on_one_thin_book(window_close):
    window = windows.m15_window({"ticker": TICKER, "close_time": window_close, "line": "60000",
                                 "strike_type": "greater_or_equal"})
    rules = [_always_yes("alpha"), _always_yes("beta")]
    states, events = {}, []
    for rule in rules:
        states[rule["id"]], _ = engine.start(rule, window, window.opens_ms)
    for left in (20, 19):
        t = tick(ts_ms=window.closes_ms - left * 1000, size="15")
        states, more = engine.advance(window, rules, states, {TICKER: t}, KNOWN)
        events += more
    fill_tick = window.closes_ms - 19_000
    return window, events, fills.debit_order(window.id, fill_tick, ["alpha", "beta"])


def test_two_strategies_wanting_more_than_the_size_take_turns_by_the_rotation():
    firsts = set()
    for close in ("2026-12-03T15:00:00Z", "2026-12-03T15:15:00Z", "2026-12-03T15:30:00Z",
                  "2026-12-03T15:45:00Z", "2026-12-03T16:00:00Z", "2026-12-03T16:15:00Z",
                  "2026-12-03T16:30:00Z", "2026-12-03T16:45:00Z"):
        window, events, order = _two_strategies_on_one_thin_book(close)
        filled = [e["strategy"] for e in events if e["kind"] == "fill"]
        thin = [(e["strategy"], e["reason"]) for e in events if e["kind"] == "skip"]
        assert filled == [order[0]], window.id
        assert thin == [(order[1], "book too thin")], window.id
        firsts.add(order[0])
    assert firsts == {"alpha", "beta"}, "the same strategy got first call on every window"


# ---- resting sells ----

def test_a_resting_sell_fills_at_its_offer_not_the_better_bid():
    shared = fills.SharedSize()
    assert fills.resting_sell(D("0.60"), 10, tick(yes_bid="0.62", yes_ask="0.63"), "yes", shared)


def test_a_resting_sell_never_fills_when_the_bid_size_is_short():
    t = tick(yes_bid="0.62", yes_ask="0.63", yes_bid_size="9", no_ask_size="9")
    assert not fills.resting_sell(D("0.60"), 10, t, "yes", fills.SharedSize())


def test_a_resting_sell_needs_a_fresh_sane_bid_that_reaches_it():
    shared = fills.SharedSize()
    assert not fills.resting_sell(D("0.60"), 10, tick(yes_bid="0.59", yes_ask="0.63"), "yes", shared)
    assert not fills.resting_sell(D("0.60"), 10, tick(yes_bid="0.62", yes_ask="0.63", age=2001), "yes", shared)
    assert not fills.resting_sell(D("0.60"), 10, tick(yes_bid="0.62", yes_ask="0.62"), "yes", shared)
    assert not fills.resting_sell(D("0.60"), 10, tick(yes_bid=None), "yes", shared)
    assert fills.resting_sell(D("0.60"), 10, tick(yes_bid="0.60", yes_ask=None), "yes", shared)


def test_resting_sells_share_the_bid_size_too():
    shared, t = fills.SharedSize(), tick(yes_bid="0.62", yes_ask="0.63", size="15")
    assert fills.resting_sell(D("0.60"), 10, t, "yes", shared)
    assert not fills.resting_sell(D("0.60"), 10, t, "yes", shared)
    assert fills.resting_sell(D("0.60"), 5, t, "yes", shared)
