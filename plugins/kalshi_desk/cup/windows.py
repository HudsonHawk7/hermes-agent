"""Which markets make a window, and which of its legs a rule trades. Pure functions over market rows.

A market row is the dict `markets.market_view` returns plus `strike_type` and `cap` (cap_strike).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from .types import Leg, Window

# The series the Cup trades, by part: series.py lists the desk's series for the screen and names no roles.
CUP_SERIES = {"m15": "KXBTC15M", "strike": "KXBTCD", "bracket": "KXBTC"}
M15_MS = 900_000
HOURLY_MS = 3_600_000
DEFAULT_HOURLY = "strike_nearest_spot"
HOURLY_KINDS = ("strike_nearest_spot", "brackets_around_spot")
BRACKET_ROLES = ("bracket_low", "bracket_mid", "bracket_high")
ABOVE_TYPES = ("greater", "greater_or_equal")
TAIL_TYPES = ("greater", "greater_or_equal", "less", "less_or_equal")
# Range brackets are written like 60,000.00 to 60,099.99, so the next one starts a cent above this one's cap.
ADJACENT_GAP = Decimal("0.01")
ZERO = Decimal(0)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def to_decimal(value, what: str) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{what} is not a number: {value!r}")
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"{what} is not a number: {value!r}") from None
    if not number.is_finite():
        raise ValueError(f"{what} is not a finite number: {value!r}")
    return number


def close_ms(market: dict) -> int:
    text = market.get("close_time")
    if not text:
        raise ValueError(f"market {market.get('ticker')} has no close_time")
    moment = datetime.fromisoformat(str(text))
    if moment.tzinfo is None:
        raise ValueError(f"market {market.get('ticker')} close_time has no time zone: {text}")
    return (moment - _EPOCH) // timedelta(milliseconds=1)


def window_id(family: str, closes_ms: int) -> str:
    if closes_ms % 60_000:
        raise ValueError(f"a window closes on a whole minute; {closes_ms} ms does not")
    moment = _EPOCH + timedelta(milliseconds=closes_ms)
    return f"{family}:{moment:%Y%m%dT%H%M}Z"


def _ticker(market):
    ticker = market.get("ticker")
    if not ticker:
        raise ValueError("market row has no ticker")
    return ticker


def _above_line(market):
    kind = market.get("strike_type")
    if kind not in ABOVE_TYPES:
        raise ValueError(f"market {_ticker(market)} has strike_type {kind!r}, not an above-the-line market")
    return to_decimal(market.get("line"), f"line of {_ticker(market)}")


def m15_window(market: dict) -> Window:
    """One KXBTC15M market: its last 900 s. A null line is kept; line rules then skip `no line`."""
    closes = close_ms(market)
    leg = Leg(_ticker(market), "m15", _above_line(market), to_decimal(market.get("cap"), "cap"))
    return Window(id=window_id("m15", closes), family="m15", opens_ms=closes - M15_MS, closes_ms=closes,
                  legs=(leg,), n=None)


def _nearest_strike(strike_markets, spot):
    seen = {}
    for market in strike_markets:
        line = _above_line(market)
        if line is None:
            raise ValueError(f"strike market {_ticker(market)} has no line")
        if line in seen:
            raise ValueError(f"two strike markets share the line {line}: {seen[line]} and {_ticker(market)}")
        seen[line] = _ticker(market)
    if not seen:
        return None
    line = min(seen, key=lambda value: (abs(value - spot), value))
    return Leg(seen[line], "strike", line, None)


def _brackets(bracket_markets, spot):
    ranges = []
    for market in bracket_markets:
        kind = market.get("strike_type")
        if kind in TAIL_TYPES:
            continue
        if kind != "between":
            raise ValueError(f"bracket market {_ticker(market)} has strike_type {kind!r}")
        floor = to_decimal(market.get("line"), f"line of {_ticker(market)}")
        cap = to_decimal(market.get("cap"), f"cap of {_ticker(market)}")
        if floor is None or cap is None or floor >= cap:
            raise ValueError(f"bracket market {_ticker(market)} needs a line below its cap")
        ranges.append((floor, cap, _ticker(market)))
    ranges.sort()
    holders = [index for index, (floor, cap, _t) in enumerate(ranges) if floor <= spot <= cap]
    if not holders:
        return ()
    mid = holders[0]
    legs = []
    if mid > 0 and ZERO <= ranges[mid][0] - ranges[mid - 1][1] <= ADJACENT_GAP:
        floor, cap, ticker = ranges[mid - 1]
        legs.append(Leg(ticker, "bracket_low", floor, cap))
    floor, cap, ticker = ranges[mid]
    legs.append(Leg(ticker, "bracket_mid", floor, cap))
    if mid + 1 < len(ranges) and ZERO <= ranges[mid + 1][0] - ranges[mid][1] <= ADJACENT_GAP:
        floor, cap, ticker = ranges[mid + 1]
        legs.append(Leg(ticker, "bracket_high", floor, cap))
    return tuple(legs)


def hourly_window(strike_markets, bracket_markets, spot_at_open: Decimal) -> Window:
    """One hourly close: the above/below strike nearest spot (ties to the lower) and the range bracket holding spot
    with its adjacent neighbours. Picked once at the open tick; a missing piece is simply absent."""
    if not isinstance(spot_at_open, Decimal):
        raise ValueError("the hourly legs are picked from spot at the open, and there is no spot")
    markets = list(strike_markets) + list(bracket_markets)
    if not markets:
        raise ValueError("an hourly window needs at least one market")
    closes = {close_ms(market) for market in markets}
    if len(closes) != 1:
        raise ValueError("the hourly markets given do not share one close time")
    closes_at = closes.pop()
    strike = _nearest_strike(strike_markets, spot_at_open)
    legs = ((strike,) if strike else ()) + _brackets(bracket_markets, spot_at_open)
    return Window(id=window_id("hourly", closes_at), family="hourly", opens_ms=closes_at - HOURLY_MS,
                  closes_ms=closes_at, legs=legs, n=None)


def hourly_kind(rule: dict) -> str:
    return (rule.get("market") or {}).get("hourly", DEFAULT_HOURLY)


def takes_part(rule: dict, window: Window) -> bool:
    return rule["family"] in ("both", window.family)


def _wanted_roles(rule, window):
    if window.family == "m15":
        return ("m15",)
    return BRACKET_ROLES if hourly_kind(rule) == "brackets_around_spot" else ("strike",)


def eligible(rule: dict, window: Window) -> list[Leg]:
    """The legs this rule trades on this window, in the window's leg order."""
    if not takes_part(rule, window):
        return []
    roles = _wanted_roles(rule, window)
    return [leg for leg in window.legs if leg.role in roles]


def missing_roles(rule: dict, window: Window) -> list[str]:
    """Legs this rule would trade that the window does not have (the edge of a bracket ladder, a missing market)."""
    if not takes_part(rule, window):
        return []
    present = {leg.role for leg in window.legs}
    return [role for role in _wanted_roles(rule, window) if role not in present]
