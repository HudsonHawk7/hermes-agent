"""Dollar strings from the public book, kept as integer cents."""
from __future__ import annotations

from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, InvalidOperation


def _cents(value, rounding):
    if value is None or value == "":
        return None
    try:
        cents = (Decimal(str(value)) * 100).quantize(Decimal(1), rounding=rounding)
    except InvalidOperation as exc:
        raise ValueError(f"price is not a dollar amount: {value!r}") from exc
    return int(cents)


def dollars_to_cents(value):
    """'0.5200' -> 52. None stays None. Never a guessed zero."""
    return _cents(value, ROUND_HALF_UP)


def dollars_to_cents_up(value):
    """What a buy pays in whole cents: Kalshi quotes tenths of a cent under 10c and over 90c, and a paper buy at
    '0.0420' pays 5, never the 4 that would beat the real ask."""
    return _cents(value, ROUND_CEILING)


def dollars_to_cents_down(value):
    """What a sale gets in whole cents: '0.9290' -> 92, never the 93 that would beat the real bid."""
    return _cents(value, ROUND_FLOOR)


def cents_to_dollars(cents):
    if cents is None:
        return None
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(int(cents)), 100)
    return f"{sign}{whole}.{frac:02d}"


def contracts_from_fp(value):
    """Fixed-point contract size. None stays None so a missing size is not zero."""
    if value is None or value == "":
        return None
    try:
        count = Decimal(str(value)).to_integral_value(rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f"size is not a number: {value!r}") from exc
    return int(count)
