"""Exact money for the Cup: Decimal dollar prices in, integer centicents out. Never a float."""
from __future__ import annotations

from decimal import ROUND_CEILING, Decimal, localcontext

from ..fees import CENTICENTS_PER_DOLLAR

FINE_TICK = Decimal("0.001")
COARSE_TICK = Decimal("0.01")
FINE_BELOW = Decimal("0.10")
FINE_ABOVE = Decimal("0.90")
LOWEST_PRICE = FINE_TICK
ONE = Decimal(1)
_FOUR_PLACES = Decimal("0.0001")


def _price(price):
    if not isinstance(price, Decimal):
        raise TypeError(f"a price must be a Decimal in dollars, got {type(price).__name__}")
    if not price.is_finite():
        raise ValueError(f"a price must be a finite number, got {price}")
    return price


def price_cc(price: Decimal) -> int:
    """Dollars to centicents per contract. A price finer than a centicent is refused, never truncated."""
    cc = _price(price) * CENTICENTS_PER_DOLLAR
    if cc != cc.to_integral_value():
        raise ValueError(f"price {price} has more than four decimal places")
    return int(cc)


def price_text(price: Decimal) -> str:
    """The canonical event string for a price: four places, as Kalshi writes its *_dollars fields."""
    price_cc(price)
    return format(price.quantize(_FOUR_PLACES), "f")


def fee_cc(contracts: int, price: Decimal, rate: Decimal) -> int:
    """One fill's fee in centicents: ceil(rate * C * P * (1 - P) * 10000), exact."""
    if not isinstance(contracts, int) or isinstance(contracts, bool) or contracts < 0:
        raise ValueError(f"contracts must be a whole number 0 or more, got {contracts!r}")
    _price(price)
    if not ONE >= price >= 0:
        raise ValueError(f"price {price} is outside 0 to 1 dollar")
    if not isinstance(rate, Decimal):
        raise TypeError(f"the fee rate must be a Decimal, got {type(rate).__name__}")
    with localcontext() as ctx:
        ctx.prec = 60
        raw = rate * contracts * price * (ONE - price) * CENTICENTS_PER_DOLLAR
        return int(raw.to_integral_value(rounding=ROUND_CEILING))


def tick_size(price: Decimal) -> Decimal:
    """A tenth of a cent under 10c and over 90c, a cent between."""
    _price(price)
    if price < FINE_BELOW or price > FINE_ABOVE:
        return FINE_TICK
    return COARSE_TICK


def round_up_to_tick(price: Decimal) -> Decimal:
    if _price(price) <= 0:
        raise ValueError(f"price {price} must be above zero to sit on a tick")
    tick = tick_size(price)
    return ((price / tick).to_integral_value(rounding=ROUND_CEILING) * tick).quantize(tick)
