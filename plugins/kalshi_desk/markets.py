"""Parse the public market payload. No invented history."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .errors import KalshiError
from .money import contracts_from_fp, dollars_to_cents, dollars_to_cents_down, dollars_to_cents_up

# Kalshi tickers are letters, digits, dots and hyphens ("KXBTCD-26DEC0310-T52699.99"). No slash, so a ticker can
# never step out of /markets/{ticker} into another path.
TICKER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
BOOK_DEPTH = 15


def clean_ticker(value, field="ticker"):
    text = value.strip() if isinstance(value, str) else ""
    if not TICKER_PATTERN.match(text):
        raise KalshiError(400, f"{field} is not a Kalshi ticker: {str(value)[:80]!r}", field=field)
    return text


def _text(row, key):
    value = row.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def market_view(row):
    if not isinstance(row, dict):
        raise ValueError("market row is not an object")
    ticker = _text(row, "ticker")
    if not ticker:
        raise ValueError("market row has no ticker")
    return {
        "ticker": ticker,
        "event_ticker": _text(row, "event_ticker"),
        "title": _text(row, "title"),
        "status": _text(row, "status"),
        "result": _text(row, "result") or "",
        "line": row.get("floor_strike"),
        "strike_type": _text(row, "strike_type"),
        "cap": row.get("cap_strike"),
        "yes_sub_title": _text(row, "yes_sub_title"),
        "open_time": _text(row, "open_time"),
        "close_time": _text(row, "close_time"),
        # never better than the paper book can fill or close at: an ask rounds up, a bid down (last is half-up)
        "yes_bid_cents": dollars_to_cents_down(row.get("yes_bid_dollars")),
        "yes_ask_cents": dollars_to_cents_up(row.get("yes_ask_dollars")),
        "no_bid_cents": dollars_to_cents_down(row.get("no_bid_dollars")),
        "no_ask_cents": dollars_to_cents_up(row.get("no_ask_dollars")),
        "last_cents": dollars_to_cents(row.get("last_price_dollars")),
        "yes_bid_dollars": _text(row, "yes_bid_dollars"),
        "yes_ask_dollars": _text(row, "yes_ask_dollars"),
        "no_bid_dollars": _text(row, "no_bid_dollars"),
        "no_ask_dollars": _text(row, "no_ask_dollars"),
        "last_price_dollars": _text(row, "last_price_dollars"),
        "volume_fp": _text(row, "volume_fp"),
        "yes_ask_size": contracts_from_fp(row.get("yes_ask_size_fp")),
        "yes_bid_size": contracts_from_fp(row.get("yes_bid_size_fp")),
        "no_ask_size": contracts_from_fp(row.get("no_ask_size_fp")),
        "no_bid_size": contracts_from_fp(row.get("no_bid_size_fp")),
    }


def markets_from(body):
    rows = body.get("markets") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise ValueError("markets payload has no markets list")
    return [market_view(row) for row in rows]


def _bids(rows, depth):
    """One side's resting bids, best (highest) first. Kalshi sends them ascending; the order is not trusted."""
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ValueError("orderbook side is not a list")
    levels = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            raise ValueError(f"orderbook level is not [price, size]: {row!r}")
        price, size = str(row[0]).strip(), str(row[1]).strip()
        try:
            exact, amount = Decimal(price), Decimal(size)
        except InvalidOperation as exc:
            raise ValueError(f"orderbook level is not numbers: {row!r}") from exc
        if not exact.is_finite() or not amount.is_finite():
            raise ValueError(f"orderbook level is not numbers: {row!r}")
        levels.append((exact, [dollars_to_cents_down(price), price, float(amount)]))
    levels.sort(key=lambda level: level[0], reverse=True)
    return [level for _exact, level in levels[:depth]]


def book_from(body, depth=BOOK_DEPTH):
    """``GET /markets/{ticker}/orderbook``: each level ``[cents rounded down, Kalshi's dollars string, size]``."""
    book = body.get("orderbook_fp") if isinstance(body, dict) else None
    if not isinstance(book, dict):
        raise ValueError("orderbook payload has no orderbook_fp")
    return {"yes_bids": _bids(book.get("yes_dollars"), depth), "no_bids": _bids(book.get("no_dollars"), depth)}


def bars_from(body):
    """Only the candles the public call returned. No padding."""
    rows = body.get("candlesticks") if isinstance(body, dict) else None
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ValueError("candlesticks payload is not a list")
    bars = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        price = row.get("price") if isinstance(row.get("price"), dict) else {}
        yes_bid = row.get("yes_bid") if isinstance(row.get("yes_bid"), dict) else {}
        yes_ask = row.get("yes_ask") if isinstance(row.get("yes_ask"), dict) else {}
        close = price.get("close_dollars") if isinstance(price, dict) else None
        bid_close = yes_bid.get("close_dollars") if isinstance(yes_bid, dict) else None
        ask_close = yes_ask.get("close_dollars") if isinstance(yes_ask, dict) else None
        bars.append({
            "end_period_ts": row.get("end_period_ts"),
            "yes_close_cents": dollars_to_cents(close),
            "yes_bid_close_cents": dollars_to_cents(bid_close),
            "yes_ask_close_cents": dollars_to_cents(ask_close),
            "volume_fp": row.get("volume_fp"),
        })
    return bars
