"""Exact money for the Cup, and the vocabulary types refusing inexact input."""
from decimal import Decimal

import pytest

from plugins.kalshi_desk import fees
from plugins.kalshi_desk.cup import money
from plugins.kalshi_desk.cup.types import Known, Leg, M15Call, Tick, Window

RATE = fees.SCHEDULE_TAKER_RATE
D = Decimal


def test_the_schedule_rate_is_the_one_the_cup_freezes():
    assert RATE == D("0.07")


def test_fee_table_from_the_schedule_100_contracts_at_50_cents_is_175_dollars():
    assert money.fee_cc(100, D("0.50"), RATE) == 17500
    assert fees.cents_from_centicents(17500) == 175


def test_fee_table_from_the_schedule_100_contracts_at_1_cent():
    # 0.07 * 100 * 0.01 * 0.99 = $0.0693 = 693 centicents exactly; the schedule's table prints it as $0.07 because
    # it shows whole cents. The Cup keeps centicents (ruling 6), so 693, which rounds up to the table's 7 cents.
    assert money.fee_cc(100, D("0.01"), RATE) == 693
    assert fees.cents_from_centicents(693) == 7


def test_fee_matches_the_desk_function_on_whole_cent_prices():
    for contracts, cents in ((100, 50), (100, 1), (10, 98), (10, 1), (10, 62), (37, 13)):
        assert money.fee_cc(contracts, D(cents) / 100, RATE) == fees.fee_centicents(contracts, cents, "0.07")


def test_fee_on_tenths_of_a_cent_is_exact_not_truncated():
    # 0.07 * 10 * 0.995 * 0.005 * 10000 = 34.825 -> 35; the whole-cent desk function would price 0.99 instead.
    assert money.fee_cc(10, D("0.995"), RATE) == 35
    assert money.fee_cc(10, D("0.005"), RATE) == 35
    # 0.07 * 1 * 0.0995 * 0.9005 * 10000 = 62.719825 -> 63
    assert money.fee_cc(1, D("0.0995"), RATE) == 63


def test_fee_at_the_edges_is_zero():
    assert money.fee_cc(0, D("0.50"), RATE) == 0
    assert money.fee_cc(10, D("1.00"), RATE) == 0
    assert money.fee_cc(10, D("0"), RATE) == 0


@pytest.mark.parametrize("bad", [
    lambda: money.fee_cc(10, 0.5, RATE),
    lambda: money.fee_cc(True, D("0.5"), RATE),
    lambda: money.fee_cc(-1, D("0.5"), RATE),
    lambda: money.fee_cc(10, D("1.01"), RATE),
    lambda: money.fee_cc(10, D("0.5"), 0.07),
])
def test_fee_refuses_inexact_or_impossible_input(bad):
    with pytest.raises((TypeError, ValueError)):
        bad()


def test_price_cc_reads_tenths_of_a_cent_exactly():
    assert money.price_cc(D("0.52")) == 5200
    assert money.price_cc(D("0.5200")) == 5200
    assert money.price_cc(D("0.0995")) == 995
    assert money.price_cc(D("0.905")) == 9050
    assert money.price_cc(D("0.520000")) == 5200


def test_price_cc_refuses_a_price_finer_than_a_centicent_or_a_float():
    with pytest.raises(ValueError, match="more than four decimal places"):
        money.price_cc(D("0.00005"))
    with pytest.raises(TypeError):
        money.price_cc(0.52)


def test_price_text_is_four_places():
    assert money.price_text(D("0.6")) == "0.6000"
    assert money.price_text(D("0.100")) == "0.1000"
    assert money.price_text(D("0.0995")) == "0.0995"


@pytest.mark.parametrize("price, tick", [
    ("0.0995", "0.001"), ("0.0999", "0.001"), ("0.10", "0.01"), ("0.50", "0.01"),
    ("0.90", "0.01"), ("0.905", "0.001"), ("0.9001", "0.001"),
])
def test_tick_size(price, tick):
    assert money.tick_size(D(price)) == D(tick)


@pytest.mark.parametrize("price, rounded", [
    ("0.0995", "0.100"), ("0.0991", "0.100"), ("0.0012", "0.002"), ("0.10", "0.10"), ("0.101", "0.11"),
    ("0.612", "0.62"), ("0.8951", "0.90"), ("0.90", "0.90"), ("0.9001", "0.901"), ("0.905", "0.905"),
    ("0.9054", "0.906"), ("1.008", "1.008"),
])
def test_round_up_to_tick(price, rounded):
    assert money.round_up_to_tick(D(price)) == D(rounded)


def test_round_up_to_tick_refuses_zero():
    with pytest.raises(ValueError):
        money.round_up_to_tick(D("0"))


def _tick(**changes):
    base = dict(ts_ms=1, left_s=899.0, ticker="T", yes_bid=D("0.49"), yes_ask=D("0.50"), no_bid=D("0.50"),
                no_ask=D("0.51"), yes_bid_size=D("5"), yes_ask_size=D("5"), no_bid_size=D("5"),
                no_ask_size=D("5"), quote_age_ms=10, spot=D("60000.10"), spot_age_ms=10, line=D("60000"))
    base.update(changes)
    return Tick(**base)


def test_tick_takes_exact_decimals_and_none():
    tick = _tick(yes_bid=None, spot=None, spot_age_ms=None)
    assert tick.yes_ask == D("0.50") and tick.yes_bid is None


@pytest.mark.parametrize("changes", [{"yes_ask": 0.5}, {"spot": 60000.1}, {"ts_ms": 1.5}, {"ticker": ""},
                                     {"quote_age_ms": True}, {"line": D("NaN")}])
def test_tick_refuses_floats_and_nonsense(changes):
    with pytest.raises((TypeError, ValueError)):
        _tick(**changes)


def test_leg_window_and_known_refuse_impossible_values():
    with pytest.raises(ValueError, match="role"):
        Leg("T", "middle", None, None)
    with pytest.raises(ValueError, match="closes before it opens"):
        Window("m15:20261203T1500Z", "m15", 10, 10, (), None)
    with pytest.raises(ValueError, match="m15 or hourly"):
        Window("x", "daily", 0, 10, (), None)
    with pytest.raises(ValueError, match="rate"):
        Known(rate=None, last_result=None, family="m15")
    with pytest.raises(ValueError, match="last_result"):
        Known(rate=RATE, last_result="scalar", family="m15")
    with pytest.raises(ValueError, match="Known.family"):
        Known(rate=RATE, last_result=None, family="both")
    assert Window("w", "m15", 0, 900_000, (), None).length_ms == 900_000


def call(slot, verdict="yes", decided_ms=1_000, window_id="m15:20261203T1515Z"):
    return M15Call(slot=slot, window_id=window_id, call=verdict, decided_ms=decided_ms)


def test_a_15_minute_call_names_a_quarter_a_side_and_a_whole_ms():
    assert call(3, "no").call == "no"
    with pytest.raises(ValueError, match="quarter of the hour"):
        call(4)
    with pytest.raises(ValueError, match="yes or no"):
        call(0, "up")
    with pytest.raises(TypeError, match="whole number"):
        call(0, decided_ms=1.5)
    with pytest.raises(ValueError, match="window_id"):
        call(0, window_id="")


def test_known_keeps_calls_per_strategy_one_per_quarter_and_only_for_an_hour():
    known = Known(rate=RATE, last_result=None, family="hourly", m15_calls={"a": (call(0), call(1)), "b": ()})
    assert [c.slot for c in known.m15_calls["a"]] == [0, 1]
    with pytest.raises(ValueError, match="names one quarter twice"):
        Known(rate=RATE, last_result=None, family="hourly", m15_calls={"a": (call(0), call(0, "no"))})
    with pytest.raises(TypeError, match="tuple of M15Call"):
        Known(rate=RATE, last_result=None, family="hourly", m15_calls={"a": [call(0)]})
    with pytest.raises(ValueError, match="only known on an hourly window"):
        Known(rate=RATE, last_result=None, family="m15", m15_calls={"a": (call(0),)})
