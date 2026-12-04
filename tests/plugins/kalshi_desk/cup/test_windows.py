"""Windows: ids, the hourly legs chosen once at the open, and which legs each rule trades."""
from decimal import Decimal

import pytest

from plugins.kalshi_desk.cup import windows
from plugins.kalshi_desk.cup.types import Leg

D = Decimal
CLOSE = "2026-12-03T15:00:00Z"
CLOSE_MS = 1_796_310_000_000


def m15_row(**changes):
    row = {"ticker": "KXBTC15M-26DEC031000-00", "close_time": CLOSE, "line": 60012.34,
           "strike_type": "greater_or_equal", "cap": None}
    row.update(changes)
    return row


def strike(line, close=CLOSE):
    return {"ticker": f"KXBTCD-26DEC0310-T{line}", "close_time": close, "line": line, "strike_type": "greater"}


def bracket(floor, cap, close=CLOSE, kind="between"):
    return {"ticker": f"KXBTC-26DEC0310-B{floor}", "close_time": close, "line": floor, "cap": cap,
            "strike_type": kind}


LADDER = [bracket("59900", "59999.99"), bracket("60000", "60099.99"), bracket("60100", "60199.99"),
          bracket("60200", "60299.99")]


def rule(family="both", hourly="strike_nearest_spot"):
    return {"schema": 1, "id": "r", "owner": "test", "control": False, "family": family,
            "market": {"hourly": hourly}, "entry": {"at": {"open": True}, "side": "yes"},
            "sizing": {"contracts": 10}}


def roles(window):
    return [(leg.role, leg.ticker) for leg in window.legs]


def test_close_time_and_window_ids_are_utc_minutes():
    assert windows.close_ms({"ticker": "x", "close_time": CLOSE}) == CLOSE_MS
    assert windows.close_ms({"ticker": "x", "close_time": "2026-12-03T10:00:00-05:00"}) == CLOSE_MS
    assert windows.window_id("m15", CLOSE_MS) == "m15:20261203T1500Z"
    assert windows.window_id("hourly", CLOSE_MS + 900_000) == "hourly:20261203T1515Z"
    with pytest.raises(ValueError, match="whole minute"):
        windows.window_id("m15", CLOSE_MS + 30_000)
    with pytest.raises(ValueError, match="time zone"):
        windows.close_ms({"ticker": "x", "close_time": "2026-12-03T15:00:00"})


def test_a_15_minute_window_is_its_market_last_900_seconds():
    window = windows.m15_window(m15_row())
    assert window.id == "m15:20261203T1500Z"
    assert (window.family, window.opens_ms, window.closes_ms, window.n) == ("m15", CLOSE_MS - 900_000, CLOSE_MS, None)
    assert window.legs == (Leg("KXBTC15M-26DEC031000-00", "m15", D("60012.34"), None),)


def test_a_15_minute_window_keeps_a_null_line_for_the_rules_to_skip_on():
    assert windows.m15_window(m15_row(line=None)).legs[0].line is None


def test_a_15_minute_market_must_be_an_above_the_line_market():
    with pytest.raises(ValueError, match="strike_type"):
        windows.m15_window(m15_row(strike_type="between"))


def test_nearest_strike_with_a_tie_goes_to_the_lower_strike():
    strikes = [strike("59999.99"), strike("60099.99"), strike("60199.99")]
    window = windows.hourly_window(strikes, [], D("60049.99"))
    assert roles(window) == [("strike", "KXBTCD-26DEC0310-T59999.99")]
    assert window.legs[0].line == D("59999.99")
    assert roles(windows.hourly_window(strikes, [], D("60050.00")))[0][1] == "KXBTCD-26DEC0310-T60099.99"
    assert roles(windows.hourly_window(list(reversed(strikes)), [], D("60049.99")))[0][1] == \
        "KXBTCD-26DEC0310-T59999.99"


def test_the_bracket_holding_spot_and_both_neighbours():
    window = windows.hourly_window([strike("60099.99")], LADDER, D("60150.25"))
    assert window.id == "hourly:20261203T1500Z"
    assert (window.opens_ms, window.closes_ms) == (CLOSE_MS - 3_600_000, CLOSE_MS)
    assert roles(window) == [("strike", "KXBTCD-26DEC0310-T60099.99"),
                             ("bracket_low", "KXBTC-26DEC0310-B60000"),
                             ("bracket_mid", "KXBTC-26DEC0310-B60100"),
                             ("bracket_high", "KXBTC-26DEC0310-B60200")]
    mid = window.legs[2]
    assert (mid.line, mid.cap) == (D("60100"), D("60199.99"))


def test_a_bracket_at_the_ladder_edge_has_no_lower_neighbour():
    window = windows.hourly_window([], LADDER, D("59950"))
    assert roles(window) == [("bracket_mid", "KXBTC-26DEC0310-B59900"), ("bracket_high", "KXBTC-26DEC0310-B60000")]
    window = windows.hourly_window([], LADDER, D("60299.99"))
    assert roles(window) == [("bracket_low", "KXBTC-26DEC0310-B60100"), ("bracket_mid", "KXBTC-26DEC0310-B60200")]


def test_tails_are_not_neighbours_and_a_gap_in_the_ladder_is_not_a_neighbour():
    tails = [bracket("59899.99", None, kind="less"), bracket("60299.99", None, kind="greater")]
    window = windows.hourly_window([], [LADDER[0], LADDER[2]] + tails, D("60150"))
    assert roles(window) == [("bracket_mid", "KXBTC-26DEC0310-B60100")]


def test_spot_outside_the_ladder_picks_no_brackets():
    assert windows.hourly_window([strike("60099.99")], LADDER, D("70000")).legs[0].role == "strike"
    assert len(windows.hourly_window([strike("60099.99")], LADDER, D("70000")).legs) == 1


def test_hourly_window_refuses_what_it_cannot_pick_honestly():
    with pytest.raises(ValueError, match="no spot"):
        windows.hourly_window([strike("60099.99")], LADDER, None)
    with pytest.raises(ValueError, match="one close time"):
        windows.hourly_window([strike("60099.99", close="2026-12-03T16:00:00Z")], LADDER, D("60000"))
    with pytest.raises(ValueError, match="share the line"):
        windows.hourly_window([strike("60099.99"), strike("60099.99")], [], D("60000"))
    with pytest.raises(ValueError, match="at least one market"):
        windows.hourly_window([], [], D("60000"))
    with pytest.raises(ValueError, match="strike_type"):
        windows.hourly_window([dict(strike("60099.99"), strike_type="less")], [], D("60000"))


def test_eligibility_by_family_and_hourly_kind():
    m15 = windows.m15_window(m15_row())
    hourly = windows.hourly_window([strike("60099.99")], LADDER, D("60150.25"))
    assert windows.eligible(rule("m15"), hourly) == []
    assert windows.eligible(rule("hourly"), m15) == []
    assert not windows.takes_part(rule("hourly"), m15)
    assert [leg.role for leg in windows.eligible(rule("m15"), m15)] == ["m15"]
    assert [leg.role for leg in windows.eligible(rule("both"), hourly)] == ["strike"]
    assert [leg.role for leg in windows.eligible(rule("hourly"), hourly)] == ["strike"]
    brackets = rule("both", "brackets_around_spot")
    assert [leg.role for leg in windows.eligible(brackets, hourly)] == ["bracket_low", "bracket_mid", "bracket_high"]
    assert [leg.role for leg in windows.eligible(brackets, m15)] == ["m15"]


def test_missing_legs_are_named_for_the_skip():
    edge = windows.hourly_window([], LADDER, D("59950"))
    assert windows.missing_roles(rule("both", "brackets_around_spot"), edge) == ["bracket_low"]
    assert windows.missing_roles(rule("both"), edge) == ["strike"]
    assert windows.missing_roles(rule("m15"), edge) == []
    full = windows.hourly_window([strike("60099.99")], LADDER, D("60150.25"))
    assert windows.missing_roles(rule("both", "brackets_around_spot"), full) == []
