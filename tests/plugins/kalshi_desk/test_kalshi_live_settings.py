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


def test_a_missing_cap_is_none_not_a_default():
    assert settings.live_cap_cents({}, ORDER_CAP) is None
    assert settings.live_cap_cents(_cfg("  "), ORDER_CAP) is None
