"""Kalshi's trading fee, from the fee schedule the exchange publishes. Paper fills pay it so the book is honest.

Source: https://kalshi.com/docs/kalshi-fee-schedule.pdf, "Last updated and effective: July 7, 2026", page 2:
    fees = round up(M x 0.07 x C x P x (1-P))
    P = the price of a contract in dollars (50 cents is 0.5)
    C = the number of contracts being traded
    M = the multiplier for each contract (default is 1 unless otherwise indicated)
    round up = rounds up such that the fee + positionCost is rounded to a centicent
That is the taker fee, charged on orders that match at once. A resting order pays the maker fee,
round up(M x 0.0175 x C x P x (1-P)) with M = 0 unless the series is listed; KXBTC and KXBTC15M are not in
the non-standard table (pages 6 to 11), so a resting fill there pays nothing. There is no settlement fee (page 3).
The table on page 4 checks the formula: 100 contracts at 50 cents pay $1.75, at 1 cent $0.07.

The paper desk charges every fill the taker fee at the named rate kalshi.fee_rate. It cannot tell a paper limit
that would have rested from one that would have matched at once, so its fees are an upper bound, and the report
says so. The rate is a setting, not a number in code: NULL means the book is before fees, and the pane names it.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_CEILING

from .errors import KalshiError
from .settings import FEE_RATE, setting_name

SOURCE = "Kalshi fee schedule PDF, last updated and effective July 7, 2026 (kalshi.com/docs/kalshi-fee-schedule.pdf)"
SCHEDULE_TAKER_RATE = Decimal("0.07")
CENTICENTS_PER_DOLLAR = 10000


def rate_or_none(value):
    """The named rate as a Decimal, or None when the setting is NULL. A set value that is not a rate is named."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        rate = Decimal(text)
    except InvalidOperation:
        raise KalshiError(400, f"{setting_name(FEE_RATE)} is set but not a number: {text!r}", field=setting_name(FEE_RATE)) from None
    if not rate.is_finite() or rate < 0 or rate >= 1:
        raise KalshiError(400, f"{setting_name(FEE_RATE)} must be a rate from 0 up to, not including, 1 (the schedule's is 0.07); got {text}", field=setting_name(FEE_RATE))
    return rate


def fee_centicents(contracts, price_cents, rate):
    """One trade's fee in centicents (a hundredth of a cent), rounded up the way the schedule says.

    None when the rate is NULL: the fee is unknown, not zero."""
    rate = rate_or_none(rate)
    if rate is None:
        return None
    price = Decimal(int(price_cents)) / Decimal(100)
    dollars = rate * Decimal(int(contracts)) * price * (Decimal(1) - price)
    return int((dollars * CENTICENTS_PER_DOLLAR).to_integral_value(rounding=ROUND_CEILING))


def cents_from_centicents(centicents):
    """Whole cents the trader pays, rounded up once. None stays None."""
    if centicents is None:
        return None
    return int((Decimal(int(centicents)) / Decimal(100)).to_integral_value(rounding=ROUND_CEILING))


def fee_cents(contracts, price_cents, rate):
    return cents_from_centicents(fee_centicents(contracts, price_cents, rate))
