"""Live dollar caps are whole cents. A cap is never rounded up: more than two decimals is refused by name."""
from __future__ import annotations

import pytest

from plugins.kalshi_desk import settings

ORDER_CAP = settings.LIVE_ORDER_CAP


def _cfg(value):
    return {"kalshi": {ORDER_CAP: value}}


@pytest.mark.parametrize("value,cents", [(5, 500), ("5", 500), ("2.67", 267), ("2.6700", 267), (2.5, 250),
                                         ("0.01", 1), ("1e2", 10000)])
def test_a_whole_cent_cap_is_read_exactly(value, cents):
    assert settings.live_cap_cents(_cfg(value), ORDER_CAP) == cents


@pytest.mark.parametrize("value", ["2.675", 2.675, "0.001", "0.005", "9.999"])
def test_a_cap_with_more_than_two_decimals_is_refused_not_rounded(value):
    with pytest.raises(ValueError) as exc:
        settings.live_cap_cents(_cfg(value), ORDER_CAP)
    assert "whole cents" in str(exc.value)
    assert settings.setting_name(ORDER_CAP) in str(exc.value)


@pytest.mark.parametrize("value", [0, "0", "-1", "lots", "nan", "inf", True, [5]])
def test_a_cap_that_is_not_a_positive_amount_is_refused(value):
    with pytest.raises(ValueError):
        settings.live_cap_cents(_cfg(value), ORDER_CAP)


HUGE = ["1e999999999999", "1E+999999", "9" * 5000, "1e-999999999999", "0." + "0" * 60 + "1",
        "1234567890123456789012345678901234567890.01", "123456789." + "0" * 40 + "1"]


@pytest.mark.parametrize("value", HUGE, ids=["exp-huge", "exp-past-emax", "5000-digits", "exp-tiny", "60-decimals",
                                             "40-digits", "50-significant-digits-under-the-limit"])
def test_a_cap_too_large_or_too_fine_for_exact_math_is_the_same_named_refusal(value):
    """decimal.Overflow, Inexact and the like are not ValueError: they must not escape as a raw exception, and a
    number too big to carry exactly must not reach the seal or the journal."""
    with pytest.raises(ValueError) as exc:
        settings.live_cap_cents(_cfg(value), ORDER_CAP)
    assert settings.setting_name(ORDER_CAP) in str(exc.value)


def test_a_missing_cap_is_none_not_a_default():
    assert settings.live_cap_cents({}, ORDER_CAP) is None
    assert settings.live_cap_cents(_cfg("  "), ORDER_CAP) is None
