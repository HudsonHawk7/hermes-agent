"""A written read of the public book. Information, not a pick."""
from __future__ import annotations

import re

from .money import cents_to_dollars

BANNED = ("buy", "sell", "recommend")
_BANNED_RE = re.compile(r"\b(?:" + "|".join(BANNED) + r")\b", re.IGNORECASE)


def assert_not_a_pick(text):
    hit = _BANNED_RE.search(text or "")
    if hit:
        raise ValueError(f"written read used a banned word: {hit.group(0)}")
    return text


def _cents(value):
    if value is None:
        return "not in the quote"
    return f"{value}¢"


def _money(value):
    """A dollar amount the way the Markets card prints it: commas, two decimals."""
    if value is None or value == "":
        return "not in the quote"
    text = str(value).strip()
    if text.startswith("$"):
        text = text[1:]
    try:
        from decimal import Decimal, ROUND_HALF_UP
        amount = Decimal(text).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return f"${text}"
    return f"${amount:,.2f}"


def write_read(market, spot_amount=None, settled=(), bars=()):
    """State the price, the line, the spot, and the path. Nothing else."""
    if not isinstance(market, dict) or not market.get("ticker"):
        raise ValueError("written read needs a market")
    # the public list is newest first; the path reads oldest first, the way the Research chips draw it
    path = []
    for row in reversed(list(settled)):
        result = (row.get("result") or "").strip().lower()
        if result in ("yes", "no"):
            path.append(result)
    path_text = f"oldest first, {', '.join(path)}" if path else "no settled windows in this read"
    bar_count = len(bars) if isinstance(bars, list) else 0
    spot = _money(spot_amount) if spot_amount is not None else "not in this read"
    line = market.get("line")
    gap = _gap(line, spot_amount)
    text = (
        f"{market['ticker']} yes is {_cents(market.get('yes_bid_cents'))} bid / "
        f"{_cents(market.get('yes_ask_cents'))} ask, last {_cents(market.get('last_cents'))}. "
        f"No is {_cents(market.get('no_bid_cents'))} bid / {_cents(market.get('no_ask_cents'))} ask. "
        f"The line is {_money(line)}. Spot is {spot}{gap}. "
        f"The last settled windows went {path_text}. "
        f"The chart has {bar_count} one-minute bar{'s' if bar_count != 1 else ''} returned, and no older bars. "
        f"This is the public quote, not a pick. Prices can lag the book by a few seconds."
    )
    return assert_not_a_pick(text)


def _gap(line, spot_amount):
    if line is None or spot_amount is None or spot_amount == "":
        return ""
    try:
        from decimal import Decimal
        delta = Decimal(str(spot_amount)) - Decimal(str(line))
    except Exception:
        return ""
    if delta == 0:
        return ", even with the line"
    side = "under" if delta < 0 else "over"
    return f", {cents_to_dollars(int((abs(delta) * 100).to_integral_value()))} {side} the line"
