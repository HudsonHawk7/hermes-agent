"""The decision engine on whole paths: entries, sizing ladders, take profit with buy-back, the stop ladder,
brackets, and replay determinism. Every expected number is worked out by hand in the comments."""
from decimal import Decimal

import pytest

from plugins.kalshi_desk.cup import engine, fills, rules, windows
from plugins.kalshi_desk.cup.types import Known, Tick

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


def known_for(contestants, last_result=None, results=None):
    return Known(rate=RATE, last_result=last_result,
                 results=results if results is not None else {rule["id"]: () for rule in contestants})


def run(contestants, path, *, known=None, window=M15):
    known = known or known_for(contestants)
    states, events = {}, []
    for rule in contestants:
        states[rule["id"]], more = engine.start(rule, window, window.opens_ms)
        events += more
    for ticks in path:
        if isinstance(ticks, Tick):
            ticks = {ticks.ticker: ticks}
        states, more = engine.advance(window, contestants, states, ticks, known)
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


def test_the_engine_sizes_from_the_results_known_at_the_decision():
    rule = DEFAULTS["gm-double-or-nothing-v1"]
    known = known_for([rule], results={rule["id"]: (-100, -100, -100)})
    events = run([rule], [quote(720, "0.61", "0.62"), quote(719, "0.61", "0.62")], known=known)[1]
    decision, fill = events
    assert (decision["contracts"], decision["state"]["results_used"], fill["contracts"]) == (80, 3, 80)
    with pytest.raises(ValueError, match="sizes from its results"):
        run([rule], [quote(720, "0.61", "0.62")], known=Known(rate=RATE, last_result=None, results={}))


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
    quote(896, "0.62", "0.63", bid_size="10"),   # sold at the limit 0.60, not the 0.62 bid
    quote(895, "0.51", "0.52"),                  # ask above the first entry: no buy back
    quote(894, "0.49", "0.50"),                  # buy back 1 decided at 0.50
    quote(893, "0.50", "0.51"),                  # filled at 0.51 (within a cent); limit 0.612 -> 0.62
    quote(892, "0.62", "0.63"),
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
    assert engine.score_window(fills_seen, [settle("no")], view="maker") == 41_000 - 7000
    # flat at the close, so the window scores without a settle
    assert engine.score_window(fills_seen, []) == 27_296


def _sold_on_target_at(left):
    return [quote(900, "0.49", "0.50"), quote(899, "0.49", "0.50"), quote(left, "0.60", "0.61")]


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
            quote(105, "0.35", "0.36"),     # 120 s on: 0.35, and the bid is there
            quote(104, "0.35", "0.36")]
    events = run([rule], path)[1]
    assert brief(events) == [
        ("decision", "entry", "buy", "0.5000", 900),
        ("fill", "entry", "buy", "0.5000", 899),
        ("decision", "ladder", "sell", "0.4500", 225),
        ("decision", "ladder", "sell", "0.4000", 165),
        ("decision", "ladder", "sell", "0.3500", 105),
        ("fill", "ladder", "sell", "0.3500", 105),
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
    path += [quote(50, "0.001", "0.002")]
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
            quote(224, "0.69", "0.70")]     # the bid jumps past both: it fills the ladder offer, 0.51
    assert brief(run([rule], path)[1]) == [
        ("decision", "entry", "buy", "0.5600", 900),
        ("fill", "entry", "buy", "0.5600", 899),
        ("decision", "take_profit", "sell", "0.6800", 899),
        ("decision", "ladder", "sell", "0.5100", 225),
        ("fill", "ladder", "sell", "0.5100", 224),
    ]


def test_a_resting_take_profit_the_bid_already_reached_fills_before_a_ladder_can_start():
    rule = custom("cheap-entry", exits=[TP, LADDER])
    path = [quote(900, "0.24", "0.25"),     # bought at 0.25, take profit at 0.30
            quote(899, "0.24", "0.25"),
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


def test_shared_size_is_split_by_the_rotation_inside_advance():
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
    sell = dict(buy, action="sell", contracts=20)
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
