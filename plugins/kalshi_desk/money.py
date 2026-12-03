"""Dollar strings from the public book, kept as integer cents."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, InvalidOperation


def dollars_to_cents(value):
    """'0.5200' -> 52. None stays None. Never a guessed zero."""
    if value is None or value == "":
        return None
    try:
        cents = (Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f"price is not a dollar amount: {value!r}") from exc
    return int(cents)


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
