"""Parse the public market payload. No invented history."""
from __future__ import annotations

from .money import contracts_from_fp, dollars_to_cents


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
        "yes_sub_title": _text(row, "yes_sub_title"),
        "open_time": _text(row, "open_time"),
        "close_time": _text(row, "close_time"),
        "yes_bid_cents": dollars_to_cents(row.get("yes_bid_dollars")),
        "yes_ask_cents": dollars_to_cents(row.get("yes_ask_dollars")),
        "no_bid_cents": dollars_to_cents(row.get("no_bid_dollars")),
        "no_ask_cents": dollars_to_cents(row.get("no_ask_dollars")),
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
