"""The decision engine on whole paths: entries, sizing ladders, take profit with buy-back, the stop ladder,
brackets, and replay determinism. Every expected number is worked out by hand in the comments."""
import copy
import functools
import inspect
from decimal import Decimal

import pytest

from plugins.kalshi_desk.cup import engine, fills, rules, windows
from plugins.kalshi_desk.cup.types import Known, M15Call, Tick

D = Decimal
RATE = D("0.07")
TICKER = "KXBTC15M-26DEC031500-00"
M15 = windows.m15_window({"ticker": TICKER, "close_time": "2026-12-03T15:00:00Z", "line": "60000",
                          "strike_type": "greater_or_equal"})
WID = M15.id
DEFAULTS = {rule["id"]: rule for rule in rules.load_default()}
TP = {"kind": "take_profit", "pct": 20, "rebuy": {"max": 3, "ask_lte": "entry", "stop_after_left_frac": 0.5}}
LADDER = {"kind": "stop_ladder", "from_left_frac": 0.25, "bid_below_c": 40, "start_pct": 90, "step_pct": 10,
          "every_s": 60}


def quote(left_s, bid, ask, *, window=M15, ticker=TICKER, size="100", bid_size=None, spot="60050",
          line="60000", age=100, spot_age=100):
    """A consistent book: the NO side mirrors the YES side (NO bid = 1 - YES ask, NO ask = 1 - YES bid)."""
    yes_bid = None if bid is None else D(bid)
    yes_ask = None if ask is None else D(ask)
    ask_size, bid_sz = D(size), D(size if bid_size is None else bid_size)
    return Tick(ts_ms=window.closes_ms - left_s * 1000, left_s=float(left_s), ticker=ticker,
                yes_bid=yes_bid, yes_ask=yes_ask, no_bid=None if yes_ask is None else 1 - yes_ask,
                no_ask=None if yes_bid is None else 1 - yes_bid, yes_bid_size=bid_sz, yes_ask_size=ask_size,
                no_bid_size=ask_size, no_ask_size=bid_sz, quote_age_ms=age,
                spot=None if spot is None else D(spot), spot_age_ms=spot_age, line=None if line is None else D(line))


def known_for(contestants, last_result=None, results=None, family="m15", calls=None):
    return Known(rate=RATE, last_result=last_result, family=family,
                 results=results if results is not None else {rule["id"]: () for rule in contestants},
                 m15_calls=calls if calls is not None else {})


def run(contestants, path, *, known=None, window=M15, known_at=None):
    """`known_at(ts_ms)`, when given, is what is known at each second; otherwise `known` holds for the window."""
    known = known or known_for(contestants, family=window.family)
    states, events = {}, []
    for rule in contestants:
        states[rule["id"]], more = engine.start(rule, window, window.opens_ms)
        events += more
    for ticks in path:
        if isinstance(ticks, Tick):
            ticks = {ticks.ticker: ticks}
        now = next(iter(ticks.values())).ts_ms
        states, more = engine.advance(window, contestants, states, ticks, known_at(now) if known_at else known)
        events += more
    for rule in contestants:
        states[rule["id"]], more = engine.finish(rule, states[rule["id"]], window, window.closes_ms)
        events += more
    return states, events


def brief(events, window=M15):
    """(kind, why, action or skip reason, price, seconds left) per event."""
    out = []
    for event in events:
        left = (window.closes_ms - event["ts_ms"]) // 1000
        detail = event["reason"] if event["kind"] == "skip" else event["action"]
        out.append((event["kind"], event["why"], detail, event.get("price"), left))
    return out


def custom(rule_id, *, exits=(), at=None, side="yes", family="m15", sizing=None, when=()):
    return {"schema": 1, "id": rule_id, "owner": "test", "control": False, "family": family,
            "entry": {"at": at or {"open": True}, "side": side, "when": list(when)},
            "exits": list(exits), "sizing": sizing or {"contracts": 10}}


def settle(result, ticker=TICKER):
    return {"kind": "settle", "ticker": ticker, "result": result}


def only(events, kind):
    return [event for event in events if event["kind"] == kind]


# ---- one full 15-minute path ----

EARLY = DEFAULTS["gm-early-signal-v1"]
FULL_PATH = [quote(left, "0.61", "0.62") for left in range(900, 0, -1)]


def test_early_signal_on_a_full_15_minute_path():
    _states, events = run([EARLY], FULL_PATH)
    mark = M15.closes_ms - 720_000
    assert events == [
        {"kind": "decision", "ts_ms": mark, "window": WID, "strategy": "gm-early-signal-v1", "ticker": TICKER,
         "action": "buy", "side": "yes", "contracts": 10, "price": "0.6200", "why": "entry", "tick_ts_ms": mark,
         "state": {"yes_ask": "0.6200", "no_ask": "0.3900", "spot": "60050", "line": "60000", "left_ms": 720_000}},
        {"kind": "fill", "ts_ms": mark + 1000, "window": WID, "strategy": "gm-early-signal-v1", "ticker": TICKER,
         "action": "buy", "side": "yes", "contracts": 10, "price": "0.6200", "fee_cc": 1650, "why": "entry",
         "tick_ts_ms": mark + 1000, "decision": f"{WID}|gm-early-signal-v1|decision|0"},
    ]
    fills_seen = only(events, "fill")
    # 10 x 0.62 = 62000 cc; fee ceil(0.07 * 10 * 0.62 * 0.38 * 10000) = ceil(1649.2) = 1650; a YES win pays 100000
    assert engine.score_window(fills_seen, [settle("yes")]) == 100_000 - 62_000 - 1650
    assert engine.score_window(fills_seen, [settle("yes")], view="gross") == 38_000
    assert engine.score_window(fills_seen, [settle("no")]) == -63_650


def test_early_signal_skips_inside_the_gap_and_on_the_wrong_side_of_a_missing_line():
    narrow = [quote(left, "0.61", "0.62", spot="60009.99") for left in (721, 720, 719)]
    assert brief(run([EARLY], narrow)[1]) == [("skip", "entry", "gap too small", None, 720)]
    below = [quote(left, "0.30", "0.31", spot="59900") for left in (720, 719)]
    # spot under the line buys NO, at the NO ask 1 - 0.30 = 0.70
    assert brief(run([EARLY], below)[1]) == [("decision", "entry", "buy", "0.7000", 720),
                                             ("fill", "entry", "buy", "0.7000", 719)]
    no_line = windows.m15_window({"ticker": TICKER, "close_time": "2026-12-03T15:00:00Z", "line": None,
                                  "strike_type": "greater_or_equal"})
    path = [quote(720, "0.61", "0.62", window=no_line, line=None)]
    assert brief(run([EARLY], path, window=no_line)[1], no_line) == [("skip", "entry", "no line", None, 720)]
    stale_spot = [quote(720, "0.61", "0.62", spot_age=2001)]
    assert brief(run([EARLY], stale_spot)[1]) == [("skip", "entry", "stale spot", None, 720)]


def test_a_mark_with_no_fresh_quote_is_a_skip_never_a_later_price():
    assert run([EARLY], [quote(720, "0.61", "0.62", age=2500)])[1] == [
        {"kind": "skip", "ts_ms": M15.closes_ms - 720_000, "window": WID, "strategy": "gm-early-signal-v1",
         "ticker": TICKER, "reason": "stale", "why": "entry"}]
    # the feed skipped from 723 s left to 717 s: the first tick past the mark is 3 s late
    late = [quote(723, "0.61", "0.62"), quote(717, "0.61", "0.62")]
    assert brief(run([EARLY], late)[1]) == [("skip", "entry", "stale", None, 717)]
    # no tick ever reached the mark
    assert brief(run([EARLY], [quote(800, "0.61", "0.62")])[1]) == [("skip", "entry", "no quote", None, 0)]


def test_an_entry_whose_price_ran_is_skipped_and_not_retried():
    path = [quote(720, "0.61", "0.62"), quote(719, "0.63", "0.64"), quote(718, "0.61", "0.62")]
    assert brief(run([EARLY], path)[1]) == [("decision", "entry", "buy", "0.6200", 720),
                                            ("skip", "entry", "price ran", None, 719)]


@pytest.mark.parametrize("bid, ask", [("0.54", "0.55"), ("0.69", "0.70")], ids=["fell", "rose"])
def test_an_entry_whose_next_tick_comes_12_s_late_is_stale_whichever_way_the_price_went(bid, ask):
    path = [quote(720, "0.61", "0.62"), quote(708, bid, ask), quote(707, bid, ask)]
    assert brief(run([EARLY], path)[1]) == [("decision", "entry", "buy", "0.6200", 720),
                                            ("skip", "entry", "stale", None, 708)]


def test_a_buy_with_no_next_tick_before_the_close_is_stale():
    rule = custom("last-second", at={"left_s": 1})
    assert brief(run([rule], [quote(1, "0.61", "0.62")])[1]) == [("decision", "entry", "buy", "0.6200", 1),
                                                                ("skip", "entry", "stale", None, 0)]


def test_a_repeated_or_older_tick_changes_nothing():
    doubled = []
    for tick in FULL_PATH[170:190]:
        doubled += [tick, tick]
    doubled.append(FULL_PATH[175])
    assert run([EARLY], doubled)[1] == run([EARLY], FULL_PATH[170:190])[1]


# ---- sizing ladders and the last result ----

def test_double_after_loss_goes_10_20_40_80_80_then_resets_on_a_win():
    rule = DEFAULTS["gm-double-or-nothing-v1"]
    history = []
    sizes = []
    for result in (-100, -100, -100, -100, 250, -1):
        sizes.append(engine.contracts_for(rule, tuple(history)))
        history.append(result)
    sizes.append(engine.contracts_for(rule, tuple(history)))
    assert sizes == [10, 20, 40, 80, 80, 10, 20]
    assert engine.contracts_for(rule, (-5, 0)) == 20


def test_the_engine_sizes_from_the_results_the_caller_supplies():
    rule = DEFAULTS["gm-double-or-nothing-v1"]
    known = known_for([rule], results={rule["id"]: (-100, -100, -100)})
    events = run([rule], [quote(720, "0.61", "0.62"), quote(719, "0.61", "0.62")], known=known)[1]
    decision, fill = events
    assert (decision["contracts"], decision["state"]["results_used"], fill["contracts"]) == (80, 3, 80)
    with pytest.raises(ValueError, match="sizes from its results"):
        run([rule], [quote(720, "0.61", "0.62")], known=Known(rate=RATE, last_result=None, family="m15", results={}))


def test_grow_adds_after_three_wins_in_a_row_and_resets_on_a_loss():
    rule = DEFAULTS["gm-early-signal-grow-slowly"]
    win, loss = 300, -300
    assert engine.contracts_for(rule, ()) == 10
    assert engine.contracts_for(rule, (win, win)) == 10
    assert engine.contracts_for(rule, (win,) * 3) == 12
    assert engine.contracts_for(rule, (win,) * 6) == 14
    assert engine.contracts_for(rule, (win,) * 15) == 20
    assert engine.contracts_for(rule, (win,) * 30) == 20
    assert engine.contracts_for(rule, (win,) * 6 + (loss,)) == 10
    assert engine.contracts_for(rule, (win, win, loss, win, win, win)) == 12
    assert engine.contracts_for(rule, (win, win, 0, win, win)) == 10
    known = known_for([rule], results={rule["id"]: (win,) * 3})
    assert run([rule], [quote(720, "0.61", "0.62")], known=known)[1][0]["contracts"] == 12


def test_sizing_refuses_a_result_that_is_not_whole_centicents():
    with pytest.raises(TypeError):
        engine.contracts_for(DEFAULTS["gm-double-or-nothing-v1"], (-1.5,))


def test_repeat_last_trades_only_a_known_matching_result():
    rule = DEFAULTS["gm-repeat-last-boundary"]
    path = [quote(720, "0.61", "0.62"), quote(719, "0.61", "0.62")]
    assert brief(run([rule], path, known=known_for([rule], last_result=None))[1]) == [
        ("skip", "entry", "no last result", None, 720)]
    assert brief(run([rule], path, known=known_for([rule], last_result="no"))[1]) == [
        ("skip", "entry", "not a repeat", None, 720)]
    events = run([rule], path, known=known_for([rule], last_result="yes"))[1]
    assert events[0]["state"]["last_result"] == "yes" and events[1]["kind"] == "fill"


# ---- take profit and buy back ----

TP_RULE = custom("tp-buy-back", exits=[TP])
TP_PATH = [
    quote(900, "0.49", "0.50"),                  # entry decided at 0.50
    quote(899, "0.49", "0.50"),                  # filled at 0.50; take profit rests at 0.60
    quote(898, "0.55", "0.56"),
    quote(897, "0.62", "0.63", bid_size="9"),    # bid reaches it but only 9 contracts stand there
    quote(896, "0.62", "0.63", bid_size="10"),   # the offer rested since 898, so it sells at its limit 0.60
    quote(895, "0.51", "0.52"),                  # ask above the first entry: no buy back
    quote(894, "0.49", "0.50"),                  # buy back 1 decided at 0.50
    quote(893, "0.50", "0.51"),                  # filled at 0.51 (within a cent); limit 0.612 -> 0.62
    quote(892, "0.62", "0.63"),                  # marketable on its first tick: sold at the 0.62 bid
    quote(891, "0.48", "0.49"),                  # buy back 2 at 0.49
    quote(890, "0.48", "0.49"),                  # limit 0.588 -> 0.59
    quote(889, "0.59", "0.60"),
    quote(888, "0.49", "0.50"),                  # buy back 3 at 0.50
    quote(887, "0.49", "0.50"),
    quote(886, "0.60", "0.61"),
    quote(885, "0.44", "0.45"),                  # a 4th buy back is refused
    quote(884, "0.40", "0.41"),
]


def test_take_profit_at_20_percent_then_buy_back_three_times_and_no_more():
    states, events = run([TP_RULE], TP_PATH)
    assert brief(events) == [
        ("decision", "entry", "buy", "0.5000", 900),
        ("fill", "entry", "buy", "0.5000", 899),
        ("decision", "take_profit", "sell", "0.6000", 899),
        ("fill", "take_profit", "sell", "0.6000", 896),
        ("decision", "rebuy", "buy", "0.5000", 894),
        ("fill", "rebuy", "buy", "0.5100", 893),
        ("decision", "take_profit", "sell", "0.6200", 893),
        ("fill", "take_profit", "sell", "0.6200", 892),
        ("decision", "rebuy", "buy", "0.4900", 891),
        ("fill", "rebuy", "buy", "0.4900", 890),
        ("decision", "take_profit", "sell", "0.5900", 890),
        ("fill", "take_profit", "sell", "0.5900", 889),
        ("decision", "rebuy", "buy", "0.5000", 888),
        ("fill", "rebuy", "buy", "0.5000", 887),
        ("decision", "take_profit", "sell", "0.6000", 887),
        ("fill", "take_profit", "sell", "0.6000", 886),
    ]
    assert states["tp-buy-back"].legs[0].rebuys == 3
    first_sell = only(events, "fill")[1]
    assert first_sell["decision"] == f"{WID}|tp-buy-back|decision|1"
    fills_seen = only(events, "fill")
    # gross: (60-50) + (62-51) + (59-49) + (60-50) = 41 cents x 10 contracts = 41000 cc
    # fees: buys 1750 x 4 = 7000; sells 1680 + 1650 + 1694 + 1680 = 6704
    assert engine.score_window(fills_seen, [settle("yes")], view="gross") == 41_000
    assert engine.score_window(fills_seen, [settle("yes")]) == 41_000 - 7000 - 6704
    # only the 896 sale rested; 892, 889 and 886 were marketable on their first tick and paid the taker fee
    assert [fill.get("rested") for fill in fills_seen if fill["action"] == "sell"] == [True, False, False, False]
    assert engine.score_window(fills_seen, [settle("no")], view="maker") == 41_000 - 7000 - (1650 + 1694 + 1680)
    # flat at the close, so the window scores without a settle
    assert engine.score_window(fills_seen, []) == 27_296


def _sold_on_target_at(left):
    # left + 1 is the first tick after the hole from 899: nothing sells there, and the offer has rested from then on
    return [quote(900, "0.49", "0.50"), quote(899, "0.49", "0.50"), quote(left + 1, "0.55", "0.56"),
            quote(left, "0.60", "0.61")]


def test_a_buy_back_that_does_not_fill_leaves_the_leg_free_to_buy_back_again():
    path = [quote(900, "0.49", "0.50"),     # entry decided at 0.50
            quote(899, "0.49", "0.50"),     # filled; take profit rests at 0.60
            quote(898, "0.55", "0.56"),
            quote(897, "0.60", "0.61"),     # sold at 0.60
            quote(896, "0.49", "0.50"),     # buy back 1 decided at 0.50
            quote(895, "0.51", "0.52"),     # 0.52 is more than a cent above: price ran
            quote(894, "0.48", "0.49"),     # buy back 2 decided at 0.49
            quote(893, "0.48", "0.49")]     # filled at 0.49; limit 0.588 -> 0.59
    states, events = run([TP_RULE], path)
    assert brief(events)[3:] == [
        ("fill", "take_profit", "sell", "0.6000", 897),
        ("decision", "rebuy", "buy", "0.5000", 896),
        ("skip", "rebuy", "price ran", None, 895),
        ("decision", "rebuy", "buy", "0.4900", 894),
        ("fill", "rebuy", "buy", "0.4900", 893),
        ("decision", "take_profit", "sell", "0.5900", 893),
    ]
    assert states["tp-buy-back"].legs[0].rebuys == 2, "the attempt that did not fill still counts"


def test_a_buy_back_whose_next_tick_comes_12_s_late_is_stale_and_may_be_tried_again():
    path = [quote(900, "0.49", "0.50"), quote(899, "0.49", "0.50"), quote(898, "0.55", "0.56"),
            quote(897, "0.60", "0.61"),     # sold at 0.60
            quote(896, "0.49", "0.50"),     # buy back 1 decided at 0.50
            quote(884, "0.44", "0.45"),     # 12 s later, and cheaper: still stale
            quote(883, "0.44", "0.45"),     # buy back 2 decided at 0.45
            quote(882, "0.44", "0.45")]
    states, events = run([TP_RULE], path)
    assert brief(events)[4:7] == [("decision", "rebuy", "buy", "0.5000", 896),
                                  ("skip", "rebuy", "stale", None, 884),
                                  ("decision", "rebuy", "buy", "0.4500", 883)]
    assert brief(events)[7] == ("fill", "rebuy", "buy", "0.4500", 882)
    assert states["tp-buy-back"].legs[0].rebuys == 2


def test_a_take_profit_does_not_sell_on_the_first_tick_after_a_12_s_hole():
    path = [quote(900, "0.49", "0.50"), quote(899, "0.49", "0.50"),
            quote(898, "0.55", "0.56"),     # the 0.60 offer rests
            quote(886, "0.62", "0.63"),     # 12 s hole: the bid is past the offer, but nothing sells here
            quote(885, "0.62", "0.63")]     # a rested offer sells at its own price
    assert brief(run([TP_RULE], path)[1])[3:] == [("fill", "take_profit", "sell", "0.6000", 885)]


def test_a_take_profit_the_bid_already_passes_on_its_first_tick_sells_at_that_bid():
    path = [quote(900, "0.49", "0.50"), quote(899, "0.49", "0.50"), quote(898, "0.62", "0.63")]
    events = run([TP_RULE], path)[1]
    assert brief(events)[2:] == [("decision", "take_profit", "sell", "0.6000", 899),
                                 ("fill", "take_profit", "sell", "0.6200", 898)]
    # the taker fee on the price it really sold at: ceil(0.07 x 10 x 0.62 x 0.38 x 10000) = 1650
    assert only(events, "fill")[-1]["fee_cc"] == 1650


def test_no_buy_back_in_the_second_half():
    events = run([TP_RULE], _sold_on_target_at(452) + [quote(449, "0.44", "0.45"), quote(300, "0.39", "0.40")])[1]
    assert [e["why"] for e in only(events, "decision")] == ["entry", "take_profit"]


def test_a_buy_back_at_exactly_half_time_is_still_allowed():
    events = run([TP_RULE], _sold_on_target_at(452) + [quote(450, "0.44", "0.45"), quote(449, "0.44", "0.45")])[1]
    assert brief(events)[-3:] == [("decision", "rebuy", "buy", "0.4500", 450),
                                  ("fill", "rebuy", "buy", "0.4500", 449),
                                  ("decision", "take_profit", "sell", "0.5400", 449)]


def test_no_take_profit_order_when_the_limit_reaches_a_dollar():
    events = run([TP_RULE], [quote(900, "0.83", "0.84"), quote(899, "0.83", "0.84")])[1]
    # 0.84 x 1.2 = 1.008: no order can rest there
    assert brief(events)[-1] == ("skip", "take_profit", "limit at or above 1.00", None, 899)
    events = run([TP_RULE], [quote(900, "0.82", "0.83"), quote(899, "0.82", "0.83")])[1]
    # 0.83 x 1.2 = 0.996, on the tenth-of-a-cent tick above 90 cents
    assert brief(events)[-1] == ("decision", "take_profit", "sell", "0.9960", 899)


# ---- the late stop ladder ----

def test_the_ladder_steps_90_80_70_percent_of_entry_every_60_s_and_fills_at_its_offer():
    rule = custom("late-stop", exits=[LADDER])
    path = [quote(900, "0.49", "0.50"), quote(899, "0.49", "0.50"),
            quote(226, "0.35", "0.36"),     # under 40 cents, but the last quarter starts at 225 s left
            quote(225, "0.35", "0.36"),     # offer 0.45
            quote(224, "0.35", "0.36"),
            quote(166, "0.35", "0.36"),     # 59 s on: still 0.45
            quote(165, "0.35", "0.36"),     # 60 s on: 0.40
            quote(106, "0.37", "0.38"),
            quote(105, "0.35", "0.36"),     # 120 s on: 0.35, placed now and met from the next tick
            quote(104, "0.35", "0.36")]     # the bid is there on its first tick: sold at that bid
    events = run([rule], path)[1]
    assert brief(events) == [
        ("decision", "entry", "buy", "0.5000", 900),
        ("fill", "entry", "buy", "0.5000", 899),
        ("decision", "ladder", "sell", "0.4500", 225),
        ("decision", "ladder", "sell", "0.4000", 165),
        ("decision", "ladder", "sell", "0.3500", 105),
        ("fill", "ladder", "sell", "0.3500", 104),
    ]
    ladder = only(events, "decision")[1:]
    assert [d["state"] for d in ladder] == [
        {"entry": "0.5000", "step": 0, "bid": "0.3500", "left_ms": 225_000},
        {"entry": "0.5000", "step": 1, "left_ms": 165_000},
        {"entry": "0.5000", "step": 2, "left_ms": 105_000}]
    fills_seen = only(events, "fill")
    # (35 - 50) x 10 = -150 cents; fees 1750 on the buy, ceil(0.07 x 10 x 0.35 x 0.65 x 10000) = 1593 on the sell
    assert engine.score_window(fills_seen, [settle("yes")], view="gross") == -15_000
    assert engine.score_window(fills_seen, [settle("yes")]) == -15_000 - 1750 - 1593


def test_the_ladder_never_offers_under_one_tick():
    rule = custom("floor", exits=[dict(LADDER, from_left_frac=None, from_left_s=600, every_s=50)])
    del rule["exits"][0]["from_left_frac"]
    path = [quote(900, "0.04", "0.05"), quote(899, "0.04", "0.05"), quote(601, "0.01", "0.02"),
            quote(600, "0.01", "0.02")]
    path += [quote(left, None, "0.02") for left in range(550, 50, -50)]
    # 51 ends the 49 s hole, so the 0.001 offer can sell on the tick after it
    path += [quote(51, None, "0.02"), quote(50, "0.001", "0.002")]
    events = run([rule], path)[1]
    offers = [(d["price"], (M15.closes_ms - d["ts_ms"]) // 1000) for d in only(events, "decision")[1:]]
    assert offers == [("0.0450", 600), ("0.0400", 550), ("0.0350", 500), ("0.0300", 450), ("0.0250", 400),
                      ("0.0200", 350), ("0.0150", 300), ("0.0100", 250), ("0.0050", 200), ("0.0010", 150)]
    assert brief(only(events, "fill"))[-1] == ("fill", "ladder", "sell", "0.0010", 50)


def test_the_ladder_replaces_the_take_profit_offer():
    rule = DEFAULTS["gm-take-profit-with-late-stop"]
    path = [quote(900, "0.55", "0.56"),     # 15-minute leg: lead is YES at 0.56 (NO costs 0.45)
            quote(899, "0.55", "0.56"),     # take profit at 0.672 -> 0.68
            quote(500, "0.60", "0.61"),
            quote(225, "0.30", "0.31"),     # the ladder starts at 0.504 -> 0.51 and the 0.68 offer is gone
            quote(224, "0.30", "0.31"),     # the 0.51 offer rests
            quote(223, "0.69", "0.70")]     # the bid jumps past both: the rested ladder offer sells at 0.51
    assert brief(run([rule], path)[1]) == [
        ("decision", "entry", "buy", "0.5600", 900),
        ("fill", "entry", "buy", "0.5600", 899),
        ("decision", "take_profit", "sell", "0.6800", 899),
        ("decision", "ladder", "sell", "0.5100", 225),
        ("fill", "ladder", "sell", "0.5100", 223),
    ]


def test_a_ladder_offer_the_bid_already_passes_on_its_first_tick_sells_at_that_bid():
    rule = custom("late-stop", exits=[LADDER])
    path = [quote(900, "0.29", "0.30"), quote(899, "0.29", "0.30"),     # bought at 0.30
            quote(226, "0.33", "0.34"),
            quote(225, "0.33", "0.34"),     # under 40 cents: offer 0.9 x 0.30 = 0.27
            quote(224, "0.33", "0.34")]     # an honest seller crossing a 0.33 bid gets 0.33, not 0.27
    events = run([rule], path)[1]
    assert brief(events)[2:] == [("decision", "ladder", "sell", "0.2700", 225),
                                 ("fill", "ladder", "sell", "0.3300", 224)]


def test_on_a_step_tick_the_standing_offer_meets_the_bid_before_it_is_lowered():
    rule = custom("late-stop", exits=[LADDER])
    start = [quote(900, "0.49", "0.50"), quote(899, "0.49", "0.50"),     # bought at 0.50
             quote(226, "0.35", "0.36"),
             quote(225, "0.35", "0.36"),     # offer 0.45
             quote(224, "0.35", "0.36"),     # it rests
             quote(166, "0.35", "0.36")]
    reached = run([rule], start + [quote(165, "0.46", "0.47")])[1]
    assert brief(reached)[2:] == [("decision", "ladder", "sell", "0.4500", 225),
                                  ("fill", "ladder", "sell", "0.4500", 165)], "no step-1 decision, no 0.40 sale"
    short = run([rule], start + [quote(165, "0.44", "0.45"), quote(164, "0.44", "0.45")])[1]
    assert brief(short)[2:] == [("decision", "ladder", "sell", "0.4500", 225),
                                ("decision", "ladder", "sell", "0.4000", 165),     # lowered, not sold on 165
                                ("fill", "ladder", "sell", "0.4400", 164)]         # first tick: at the bid


def test_a_resting_take_profit_the_bid_already_reached_fills_before_a_ladder_can_start():
    rule = custom("cheap-entry", exits=[TP, LADDER])
    path = [quote(900, "0.24", "0.25"),     # bought at 0.25, take profit at 0.30
            quote(899, "0.24", "0.25"),
            quote(226, "0.24", "0.25"),     # ends the hole; the offer rests
            quote(225, "0.35", "0.36")]     # in the ladder's quarter and under 40 cents, but 0.35 meets 0.30
    assert brief(run([rule], path)[1]) == [
        ("decision", "entry", "buy", "0.2500", 900),
        ("fill", "entry", "buy", "0.2500", 899),
        ("decision", "take_profit", "sell", "0.3000", 899),
        ("fill", "take_profit", "sell", "0.3000", 225),
    ]


# ---- scanning entries ----

def test_late_jump_in_buys_the_first_fresh_second_the_leader_reaches_80_cents():
    rule = DEFAULTS["gm-late-jump-in"]
    path = [quote(300, "0.89", "0.90"),            # before the last quarter
            quote(225, "0.74", "0.75"),
            quote(200, "0.78", "0.79"),
            quote(150, "0.84", "0.85", age=3000),  # stale: not a signal
            quote(149, "0.81", "0.82"),
            quote(148, "0.82", "0.83")]
    assert brief(run([rule], path)[1]) == [("decision", "entry", "buy", "0.8200", 149),
                                           ("fill", "entry", "buy", "0.8300", 148)]


def test_a_scan_that_never_fires_says_so():
    rule = DEFAULTS["gm-late-jump-in"]
    path = [quote(left, "0.69", "0.70") for left in range(225, 15, -1)]
    assert brief(run([rule], path)[1]) == [("skip", "entry", "no signal", None, 19)]
    assert brief(run([rule], path[:10])[1]) == [("skip", "entry", "no signal", None, 0)]


# ---- hourly brackets ----

HOURLY_CLOSE = "2026-12-03T16:00:00Z"


def _strike(line):
    return {"ticker": f"KXBTCD-26DEC0311-T{line}", "close_time": HOURLY_CLOSE, "line": line,
            "strike_type": "greater"}


def _bracket(floor, cap):
    return {"ticker": f"KXBTC-26DEC0311-B{floor}", "close_time": HOURLY_CLOSE, "line": floor, "cap": cap,
            "strike_type": "between"}


BRACKETS = [_bracket("59900", "59999.99"), _bracket("60000", "60099.99"), _bracket("60100", "60199.99"),
            _bracket("60200", "60299.99")]


def test_three_brackets_at_the_open_and_a_strike_rule_on_the_same_hour():
    hourly = windows.hourly_window([_strike("60099.99"), _strike("60199.99")], BRACKETS, D("60150"))
    assert [leg.role for leg in hourly.legs] == ["strike", "bracket_low", "bracket_mid", "bracket_high"]
    strike, low, mid, high = hourly.legs
    assert strike.ticker == "KXBTCD-26DEC0311-T60199.99"
    hold, always = DEFAULTS["gm-hold-three-brackets"], DEFAULTS["control-always-yes"]
    asks = {low.ticker: "0.30", mid.ticker: "0.40", high.ticker: "0.25", strike.ticker: "0.45"}

    def second(left):
        return {ticker: quote(left, str(D(ask) - D("0.01")), ask, window=hourly, ticker=ticker, spot="60150",
                              line=None)
                for ticker, ask in asks.items()}

    _states, events = run([hold, always], [second(3600), second(3599), second(20), second(19)], window=hourly)
    trades = [(e["strategy"], e["kind"], e["ticker"], e["price"], e.get("decision"))
              for e in events if e["kind"] in ("decision", "fill")]
    hold_id = f"{hourly.id}|gm-hold-three-brackets|decision"
    assert trades == [
        ("gm-hold-three-brackets", "decision", low.ticker, "0.3000", None),
        ("gm-hold-three-brackets", "decision", mid.ticker, "0.4000", None),
        ("gm-hold-three-brackets", "decision", high.ticker, "0.2500", None),
        ("gm-hold-three-brackets", "fill", low.ticker, "0.3000", f"{hold_id}|0"),
        ("gm-hold-three-brackets", "fill", mid.ticker, "0.4000", f"{hold_id}|1"),
        ("gm-hold-three-brackets", "fill", high.ticker, "0.2500", f"{hold_id}|2"),
        ("control-always-yes", "decision", strike.ticker, "0.4500", None),
        ("control-always-yes", "fill", strike.ticker, "0.4500", f"{hourly.id}|control-always-yes|decision|0"),
    ]
    held = [e for e in only(events, "fill") if e["strategy"] == "gm-hold-three-brackets"]
    settles = [settle("no", low.ticker), settle("yes", mid.ticker), settle("no", high.ticker)]
    # cost (3000 + 4000 + 2500) x 10 = 95000; the middle range pays 100000; fees 1470 + 1680 + 1313
    assert engine.score_window(held, settles, view="gross") == 5000
    assert engine.score_window(held, settles) == 5000 - 1470 - 1680 - 1313


def test_a_bracket_rule_at_the_ladder_edge_skips_the_missing_leg():
    edge = windows.hourly_window([], BRACKETS, D("59950"))
    state, events = engine.start(DEFAULTS["gm-hold-three-brackets"], edge, edge.opens_ms)
    assert events == [{"kind": "skip", "ts_ms": edge.opens_ms, "window": edge.id,
                       "strategy": "gm-hold-three-brackets", "ticker": None, "reason": "no bracket", "why": "entry"}]
    assert [leg.ticker for leg in state.legs] == ["KXBTC-26DEC0311-B59900", "KXBTC-26DEC0311-B60000"]
    _state, events = engine.start(DEFAULTS["control-always-yes"], edge, edge.opens_ms)
    assert [e["reason"] for e in events] == ["no market"]


# ---- determinism and guard rails ----

def test_the_same_ticks_replayed_give_the_same_events_in_any_rule_order():
    contestants = [EARLY, DEFAULTS["gm-double-or-nothing-v1"], DEFAULTS["control-coinflip"], TP_RULE,
                   DEFAULTS["gm-late-jump-in"]]
    path = TP_PATH + FULL_PATH[16:]
    first = run(contestants, path)
    second = run(contestants, path)
    reordered = run(list(reversed(contestants)), path)
    assert first == second
    assert first[1] == reordered[1]
    assert len(only(first[1], "fill")) > 10


LOOK_PATH = TP_PATH + FULL_PATH[17:]
LOOK_RULES = list(DEFAULTS.values())
# Seconds left at each cut: an entry's fill, a take profit, a buy back, the 12-minute mark and its fill, the
# ladder's start, a lowered offer's sale, and the last-20-seconds fill.
CUTS = (899, 896, 893, 720, 719, 225, 104, 19)


def _replay(states, ticks, known):
    events = []
    for tick in ticks:
        states, more = engine.advance(M15, LOOK_RULES, states, {tick.ticker: tick}, known)
        events += more
    for rule in LOOK_RULES:
        states[rule["id"]], more = engine.finish(rule, states[rule["id"]], M15, M15.closes_ms)
        events += more
    return events


@functools.cache
def _look_base():
    return run(LOOK_RULES, LOOK_PATH)[1]


def _changed_later(later, how):
    left = [(M15.closes_ms - tick.ts_ms) // 1000 for tick in later]
    if how == "crash":
        return [quote(s, "0.20", "0.21") for s in left]
    if how == "spike":   # with a stale quote every 7 s
        return [quote(s, "0.90", "0.91", age=5000 if s % 7 == 0 else 100) for s in left]
    if how == "holes":
        return [quote(s, "0.45", "0.46", size="5") for s in left[::3]]
    return []


def _play_to(cut_ms, known):
    """The states after every tick up to the cut, the events so far, and the ticks after the cut."""
    states, played = {}, []
    for rule in LOOK_RULES:
        states[rule["id"]], more = engine.start(rule, M15, M15.opens_ms)
        played += more
    later = [tick for tick in LOOK_PATH if tick.ts_ms > cut_ms]
    for tick in LOOK_PATH[:len(LOOK_PATH) - len(later)]:
        states, more = engine.advance(M15, LOOK_RULES, states, {tick.ticker: tick}, known)
        played += more
    return states, played, later


def test_playing_to_a_cut_and_then_on_gives_the_full_run():
    known = known_for(LOOK_RULES)
    states, played, later = _play_to(M15.closes_ms - 720_000, known)
    assert played + _replay(dict(states), later, known) == _look_base()


@pytest.mark.parametrize("cut_left", CUTS)
def test_events_up_to_a_tick_never_depend_on_any_later_tick_or_later_knowledge(cut_left):
    # The engine is pure over frozen state, so the ticks up to the cut are played once and every changed future
    # goes on from the same states. An event that a later tick back-dates to the cut or before still shows up.
    cut_ms = M15.closes_ms - cut_left * 1000
    base = _look_base()
    before = [event for event in base if event["ts_ms"] <= cut_ms]
    assert before, "a cut with nothing before it proves nothing"
    known = known_for(LOOK_RULES)
    states, played, later = _play_to(cut_ms, known)
    assert played == before
    later_known = Known(rate=RATE, last_result="yes", family="m15",
                        results={rule["id"]: (-100, -100, -100) for rule in LOOK_RULES})
    futures = {how: _replay(dict(states), _changed_later(later, how), known)
               for how in ("crash", "spike", "holes", "gone")}
    futures["known later"] = _replay(dict(states), later, later_known)
    for how, events in futures.items():
        assert [event for event in events if event["ts_ms"] <= cut_ms] == [], how
    if cut_left > 720:
        assert futures["known later"] != base[len(before):], "the 12-minute sizing comes later and must see it"
    if cut_left > 20:
        assert any(events != base[len(before):] for events in futures.values()), "this cut tests nothing"


def test_a_windows_own_settle_reaches_no_event():
    # Events come from start, step, advance and finish alone; none takes a settle or a result of this window.
    for entry in (engine.start, engine.step, engine.advance, engine.finish):
        names = set(inspect.signature(entry).parameters)
        assert not names & {"settle", "settles", "result", "results"}, entry.__name__
    events = _look_base()
    untouched = copy.deepcopy(events)
    fills_seen = only(events, "fill")
    held = {fill["ticker"] for fill in fills_seen}
    assert engine.score_window(fills_seen, [settle("yes", t) for t in held]) != \
        engine.score_window(fills_seen, [settle("no", t) for t in held])
    assert events == untouched, "scoring a settle changed no event"


def test_shared_size_is_split_by_the_debit_order_inside_advance():
    rules_ = [custom("one", at={"left_s": 20}), custom("two", at={"left_s": 20})]
    _states, events = run(rules_, [quote(20, "0.61", "0.62", size="15"), quote(19, "0.61", "0.62", size="15")])
    first, second = fills.debit_order(WID, M15.closes_ms - 19_000, ["one", "two"])
    assert [(e["strategy"], e["kind"], e.get("reason")) for e in events if e["kind"] != "decision"] == [
        (first, "fill", None), (second, "skip", "book too thin")]


def test_guard_rails_raise_with_a_plain_message():
    with pytest.raises(ValueError, match="does not trade hourly windows"):
        hourly = windows.hourly_window([_strike("60099.99")], [], D("60000"))
        engine.start(custom("m15-only"), hourly, hourly.opens_ms)
    with pytest.raises(ValueError, match="not valid"):
        engine.start(dict(custom("bad"), says="hand written"), M15, M15.opens_ms)
    state, _ = engine.start(EARLY, M15, M15.opens_ms)
    with pytest.raises(ValueError, match="exactly one state"):
        engine.advance(M15, [EARLY], {}, {}, known_for([EARLY]))
    done, _ = engine.finish(EARLY, state, M15, M15.closes_ms)
    with pytest.raises(ValueError, match="already finished"):
        engine.step(EARLY, done, M15, M15.legs[0], quote(10, "0.5", "0.6"), fills.SharedSize(), known_for([EARLY]))


def test_score_window_refuses_what_it_cannot_score():
    buy = {"kind": "fill", "ticker": TICKER, "action": "buy", "side": "yes", "contracts": 10, "price": "0.5000",
           "fee_cc": 1750}
    sell = dict(buy, action="sell", contracts=20, rested=True)
    with pytest.raises(ValueError, match="says whether it rested"):
        engine.score_window([buy, dict(buy, action="sell")], [settle("yes")])
    with pytest.raises(ValueError, match="no settle"):
        engine.score_window([buy], [])
    with pytest.raises(ValueError, match="more yes contracts than it bought"):
        engine.score_window([buy, sell], [settle("yes")])
    with pytest.raises(ValueError, match="not yes or no"):
        engine.score_window([buy], [settle("scalar")])
    with pytest.raises(ValueError, match="view"):
        engine.score_window([buy], [settle("yes")], view="best")
    with pytest.raises(TypeError):
        engine.score_window([dict(buy, price=0.5)], [settle("yes")])
    assert engine.score_window([], []) == 0


# ---- the owner's blackjack: double after a loss, press after a win, the hour follows the quarter calls ----

A_EARLY, A_WAIT = DEFAULTS["gm-blackjack-a-early"], DEFAULTS["gm-blackjack-a-wait"]
B_EARLY, B_WAIT = DEFAULTS["gm-blackjack-b-early"], DEFAULTS["gm-blackjack-b-wait"]
LOSS, WIN = -100, 100
LLWWLW = (LOSS, LOSS, WIN, WIN, LOSS, WIN)


def _sizes(rule, nets):
    """The contracts of each bet along `nets`, and of the next one."""
    return [engine.contracts_for(rule, nets[:n]) for n in range(len(nets) + 1)]


def _uncapped(rule):
    return dict(rule, sizing={"contracts": 10, "double_press": dict(rule["sizing"]["double_press"], cap=1000)})


def test_double_press_b_sequence():
    assert _sizes(B_EARLY, LLWWLW) == [10, 20, 40, 50, 63, 80, 80]
    # exact: 62.5 rounds half up to 63; 125 and 156.25 uncapped
    assert _sizes(_uncapped(B_EARLY), LLWWLW) == [10, 20, 40, 50, 63, 125, 156]


def test_double_press_a_sequence():
    assert _sizes(A_EARLY, LLWWLW) == [10, 20, 40, 13, 16, 31, 20]
    # The exact bets behind those: 12.5, 15.625, 31.25 and 19.53125, never rounded along the way.
    known = known_for([A_EARLY], results={A_EARLY["id"]: LLWWLW})
    decision = run([A_EARLY], [quote(720, "0.61", "0.62")], known=known)[1][0]
    assert decision["contracts"] == 20
    assert decision["state"]["bet_exact"] == "19.53125" and decision["state"]["results_used"] == 6
    for n, exact in ((3, "12.5"), (4, "15.625"), (5, "31.25")):
        known = known_for([A_EARLY], results={A_EARLY["id"]: LLWWLW[:n]})
        assert run([A_EARLY], [quote(720, "0.61", "0.62")], known=known)[1][0]["state"]["bet_exact"] == exact


def test_double_press_zero_net_neutral():
    for rule in (A_EARLY, B_EARLY):
        assert engine.ladder(rule, (LOSS, 0)) == engine.ladder(rule, (LOSS,)) == (20, False)
        assert engine.ladder(rule, (WIN, 0, 0)) == engine.ladder(rule, (WIN,))
        assert engine.ladder(rule, (0, 0, 0)) == (10, False)


def test_double_press_at_cap_flag_and_stays():
    assert engine.ladder(A_EARLY, (LOSS, LOSS)) == (40, False)
    assert engine.ladder(A_EARLY, (LOSS,) * 3) == (80, True), "10 x 2 x 2 x 2 reaches the cap exactly"
    assert engine.ladder(A_EARLY, (LOSS,) * 6) == (80, True), "at the cap the bet stays and trading goes on"
    assert engine.ladder(A_EARLY, (LOSS,) * 6 + (WIN,)) == (13, False), "a win snaps A back to its pressed base"
    assert engine.ladder(B_EARLY, (LOSS,) * 3 + (WIN,)) == (80, True), "B presses 80 x 1.25 and the cap holds it"
    known = known_for([A_EARLY], results={A_EARLY["id"]: (LOSS,) * 4})
    events = run([A_EARLY], [quote(720, "0.61", "0.62"), quote(719, "0.61", "0.62")], known=known)[1]
    assert (events[0]["state"]["at_cap"], events[0]["contracts"], events[1]["contracts"]) == (True, 80, 80)
    with pytest.raises(TypeError, match="whole centicents"):
        engine.ladder(A_EARLY, (LOSS, 0.5))


HOUR = windows.hourly_window([_strike("60099.99"), _strike("60199.99")], [], D("60150"))
STRIKE = HOUR.legs[0]


def hour_quote(left, bid, ask, spot="60150"):
    return quote(left, bid, ask, window=HOUR, ticker=STRIKE.ticker, line=None, spot=spot)


def quarter(slot):
    return windows.window_id("m15", HOUR.opens_ms + (slot + 1) * windows.M15_MS)


def calls(*votes):
    """One call per (slot, side); each was decided 180 s into its quarter."""
    return tuple(M15Call(slot, quarter(slot), side, HOUR.opens_ms + slot * windows.M15_MS + 180_000)
                 for slot, side in votes)


def hour_known(rule_calls, results=None):
    ids = list(rule_calls)
    return known_for([], family="hourly", calls=rule_calls,
                     results=results if results is not None else {rid: () for rid in ids})


def run_hour(rule, votes, left, bid="0.54", ask="0.55", results=None):
    known = hour_known({rule["id"]: calls(*votes)}, results=results)
    return run([rule], [hour_quote(left, bid, ask), hour_quote(left - 1, bid, ask)], known=known, window=HOUR)[1]


def test_follow_first_yes_buys_yes_no_buys_no():
    assert STRIKE.role == "strike" and STRIKE.ticker.endswith("T60199.99")
    bought = run_hour(A_EARLY, [(0, "yes")], 3300)
    # YES ask 0.55 is inside 40 to 70 cents
    assert brief(bought, HOUR) == [("decision", "entry", "buy", "0.5500", 3300), ("fill", "entry", "buy", "0.5500",
                                                                                  3299)]
    assert bought[0]["side"] == "yes" and bought[0]["state"]["m15_calls_used"] == [quarter(0)]
    sold = run_hour(A_EARLY, [(0, "no")], 3300)
    # NO ask = 1 - YES bid = 0.46
    assert sold[0]["side"] == "no" and sold[0]["price"] == "0.4600"


def test_follow_first_missing_slot0_skips_no_call_even_if_slot1_has_call():
    late_first = dict(A_WAIT, id="late-first",
                      hourly_entry=dict(A_WAIT["hourly_entry"], follow_m15={"use": "first"}))
    assert brief(run_hour(late_first, [(1, "yes"), (2, "yes")], 1200), HOUR) == [
        ("skip", "entry", "no call", None, 1200)]
    assert brief(run_hour(A_EARLY, [], 3300), HOUR) == [("skip", "entry", "no call", None, 3300)]


def test_follow_majority_2of3_follows():
    events = run_hour(A_WAIT, [(0, "yes"), (1, "no"), (2, "yes")], 1200)
    assert events[0]["side"] == "yes" and events[0]["state"]["m15_calls_used"] == [quarter(0), quarter(1),
                                                                                   quarter(2)]
    events = run_hour(A_WAIT, [(0, "no"), (2, "no")], 1200, bid="0.39", ask="0.40")
    # two calls of three are enough; NO costs 1 - 0.39 = 0.61, inside 40 to 80 cents
    assert (events[0]["side"], events[0]["price"], events[0]["state"]["m15_calls_used"]) == (
        "no", "0.6100", [quarter(0), quarter(2)])
    # a 2 to 1 majority for NO buys NO
    events = run_hour(A_WAIT, [(0, "no"), (1, "no"), (2, "yes")], 1200)
    assert events[0]["side"] == "no"


def test_follow_majority_1v1_skips_calls_split():
    assert brief(run_hour(A_WAIT, [(0, "yes"), (2, "no")], 1200), HOUR) == [
        ("skip", "entry", "calls split", None, 1200)]


def test_follow_majority_one_call_skips():
    assert brief(run_hour(A_WAIT, [(1, "yes")], 1200), HOUR) == [("skip", "entry", "too few calls", None, 1200)]
    assert brief(run_hour(A_WAIT, [], 1200), HOUR) == [("skip", "entry", "too few calls", None, 1200)]


def test_follow_ask_gate_skip_leaves_ladder_unmoved():
    after_loss = {A_EARLY["id"]: (LOSS,)}
    high = run_hour(A_EARLY, [(0, "yes")], 3300, bid="0.70", ask="0.71", results=after_loss)
    low = run_hour(A_EARLY, [(0, "yes")], 3300, bid="0.38", ask="0.39", results=after_loss)
    assert brief(high, HOUR) == brief(low, HOUR) == [("skip", "entry", "ask out of range", None, 3300)]
    # A skipped hour has no net, so the next hour is sized from the same results: still the doubled 20.
    nxt = run_hour(A_EARLY, [(0, "yes")], 3300, results=after_loss)
    assert nxt[0]["contracts"] == 20 and nxt[0]["state"]["results_used"] == 1


def test_m15_call_after_tick_raises():
    tick_ms = HOUR.closes_ms - 3_300_000
    early = (M15Call(0, quarter(0), "yes", tick_ms + 1),)
    with pytest.raises(ValueError, match="after the tick"):
        run([A_EARLY], [hour_quote(3300, "0.54", "0.55")], known=hour_known({A_EARLY["id"]: early}), window=HOUR)
    misplaced = (M15Call(0, quarter(1), "yes", HOUR.opens_ms + 180_000),)
    with pytest.raises(ValueError, match="quarter 0 of hourly:20261203T1600Z is m15:20261203T1515Z"):
        run([A_EARLY], [hour_quote(3300, "0.54", "0.55")], known=hour_known({A_EARLY["id"]: misplaced}),
            window=HOUR)
    with pytest.raises(ValueError, match="follows its 15-minute calls, and none were given"):
        run([A_EARLY], [hour_quote(3300, "0.54", "0.55")], known=hour_known({}), window=HOUR)


def test_hourly_ladder_ignores_m15_nets():
    # Two quarter-hour losses in this hour would double an m15 bet twice; the hour only reads hourly nets.
    hourly_win = {A_EARLY["id"]: (WIN,)}
    events = run_hour(A_EARLY, [(0, "yes")], 3300, results=hourly_win)
    assert events[0]["contracts"] == 13 and events[0]["state"]["bet_exact"] == "12.5"
    m15_known = known_for([A_EARLY], results={A_EARLY["id"]: (LOSS, LOSS)})
    with pytest.raises(ValueError, match="each family keeps its own results"):
        run([A_EARLY], [hour_quote(3300, "0.54", "0.55")], known=m15_known, window=HOUR)
    with pytest.raises(ValueError, match="each family keeps its own results"):
        run([A_EARLY], [quote(720, "0.61", "0.62")], known=hour_known({A_EARLY["id"]: ()}))


def test_result_settled_after_tick_not_in_known_size_unchanged():
    decided_ms = M15.closes_ms - 720_000
    loss_known = known_for([A_EARLY], results={A_EARLY["id"]: (LOSS,)})
    events = run([A_EARLY], [quote(720, "0.61", "0.62"), quote(719, "0.61", "0.62")],
                 known_at=lambda ts: loss_known if ts > decided_ms else known_for([A_EARLY]))[1]
    assert [(e["kind"], e["contracts"]) for e in events] == [("decision", 10), ("fill", 10)]
    assert events[0]["state"]["results_used"] == 0 and events[0]["state"]["bet_exact"] == "10"


FOUR = [A_EARLY, A_WAIT, B_EARLY, B_WAIT]
BLACKJACK = FOUR + [DEFAULTS["gm-blackjack-flat-early"], DEFAULTS["gm-blackjack-flat-wait"],
                    DEFAULTS["control-coinflip-ladder-a"]]


def test_replay_deterministic_and_decision_state_fields():
    votes = calls((0, "yes"), (1, "no"), (2, "yes"))
    results = {rule["id"]: (LOSS, WIN, LOSS) for rule in BLACKJACK}

    def known_at(ts):
        return hour_known({rule["id"]: tuple(c for c in votes if c.decided_ms <= ts) for rule in BLACKJACK},
                          results=results)

    path = [hour_quote(left, "0.54", "0.55") for left in range(3600, 1150, -1)]
    first = run(BLACKJACK, path, window=HOUR, known_at=known_at)
    assert first == run(BLACKJACK, path, window=HOUR, known_at=known_at)
    assert first[1] == run(list(reversed(BLACKJACK)), path, window=HOUR, known_at=known_at)[1]
    decisions = {e["strategy"]: e for e in first[1] if e["kind"] == "decision"}
    assert sorted(decisions) == sorted(rule["id"] for rule in BLACKJACK)
    a_early = decisions[A_EARLY["id"]]
    assert a_early["state"] == {"yes_ask": "0.5500", "no_ask": "0.4600", "spot": "60150", "line": "60199.99",
                                "m15_calls_used": [quarter(0)], "results_used": 3, "at_cap": False,
                                # L W L: 20, then base 12.5, then 25
                                "bet_exact": "25", "left_ms": 3_300_000}
    assert a_early["contracts"] == 25 and decisions[B_EARLY["id"]]["contracts"] == 50
    assert decisions[A_WAIT["id"]]["state"]["m15_calls_used"] == [quarter(0), quarter(1), quarter(2)]
    assert (decisions[A_WAIT["id"]]["ts_ms"], decisions[A_WAIT["id"]]["side"]) == (HOUR.closes_ms - 1_200_000, "yes")
    flat = decisions["gm-blackjack-flat-early"]
    assert flat["contracts"] == 10 and "at_cap" not in flat["state"] and "results_used" not in flat["state"]
    coin = decisions["control-coinflip-ladder-a"]
    assert coin["contracts"] == 25 and coin["state"]["m15_calls_used"] == [quarter(0)]


# ---- restore: a state rebuilt from the log is the state the ticks left ----

def _logged(events):
    """The events as the store keeps them: each with its deterministic id."""
    seen, out = {}, []
    for event in events:
        key = (event["window"], event.get("strategy") or "-", event["kind"])
        n = seen.get(key, 0)
        seen[key] = n + 1
        out.append(dict(event, id=f"{key[0]}|{key[1]}|{key[2]}|{n}"))
    return out


def _live_prefixes(rule, path):
    """(state, logged events) after each tick of *path*, never finished."""
    known = known_for([rule])
    state, events = engine.start(rule, M15, M15.opens_ms)
    for tick in path:
        states, more = engine.advance(M15, [rule], {rule["id"]: state}, {tick.ticker: tick}, known)
        state = states[rule["id"]]
        events = events + more
        yield state, _logged(events)


@pytest.mark.parametrize("rule, path", [
    (TP_RULE, TP_PATH),
    (custom("late-stop", exits=[LADDER]),
     [quote(900, "0.49", "0.50"), quote(899, "0.49", "0.50"), quote(225, "0.35", "0.36"),
      quote(224, "0.35", "0.36"), quote(165, "0.35", "0.36"), quote(105, "0.35", "0.36"), quote(104, "0.35", "0.36")]),
    (EARLY, [quote(left, "0.61", "0.62") for left in range(722, 715, -1)]),
    (custom("never-fills", at={"left_s": 800}), [quote(800, "0.61", "0.62"), quote(799, "0.70", "0.71")]),
], ids=["take-profit-and-buy-back", "stop-ladder", "early-signal", "entry-price-ran"])
def test_restore_rebuilds_the_state_the_ticks_left_after_every_tick(rule, path):
    for live, logged in _live_prefixes(rule, path):
        rebuilt, owed = engine.restore(rule, M15, logged, live.legs[0].last_ms)
        assert owed == []
        assert rebuilt == live


def test_restore_owes_the_take_profit_a_fill_placed_on_the_tick_a_runner_died_in():
    *_, (live, logged) = _live_prefixes(TP_RULE, TP_PATH[:2])
    assert [event["kind"] for event in logged] == ["decision", "fill", "decision"]
    cut = logged[:2]   # the runner died between the fill line and the take-profit line
    rebuilt, owed = engine.restore(TP_RULE, M15, cut, live.legs[0].last_ms)
    assert owed == [{key: value for key, value in logged[2].items() if key != "id"}]
    assert rebuilt.legs[0].offer.decision == logged[2]["id"]
    assert rebuilt == live


def test_restore_after_a_gap_lets_nothing_fill_across_it():
    *_, (live, logged) = _live_prefixes(TP_RULE, TP_PATH[:3])   # the 0.60 offer rests
    rebuilt, _owed = engine.restore(TP_RULE, M15, logged, live.legs[0].last_ms)
    after_gap = quote(880, "0.65", "0.66")
    states, events = engine.advance(M15, [TP_RULE], {TP_RULE["id"]: rebuilt}, {TICKER: after_gap},
                                    known_for([TP_RULE]))
    assert events == [], "the first tick after a 17 s hole sells nothing"
    states, events = engine.advance(M15, [TP_RULE], states, {TICKER: quote(879, "0.65", "0.66")},
                                    known_for([TP_RULE]))
    assert brief(events) == [("fill", "take_profit", "sell", "0.6000", 879)]
    assert events[0]["rested"] is True
