"""Parse the public market payload. No invented history."""
from __future__ import annotations

import re
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation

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
        # Kalshi's own values a day earlier: the only "change" a market the desk holds nothing in can honestly show
        "previous_yes_bid_dollars": _text(row, "previous_yes_bid_dollars"),
        "previous_price_dollars": _text(row, "previous_price_dollars"),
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


def books_from(body, names, depth=BOOK_DEPTH):
    """``GET /markets/orderbooks``: ``{ticker: levels}`` for each asked ticker Kalshi answered for, as ``book_from``
    gives them. An asked ticker missing from the answer is left out (its book then ages); one not asked is ignored."""
    rows = body.get("orderbooks") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise ValueError("orderbooks payload has no orderbooks list")
    asked = set(names)
    books = {}
    for row in rows:
        ticker = row.get("ticker") if isinstance(row, dict) else None
        if ticker in asked:
            books[ticker] = book_from(row, depth)
    return books


LISTED_FIELDS = ("yes_bid_dollars", "yes_ask_dollars", "no_bid_dollars", "no_ask_dollars")
CENT = Decimal("0.0001")


def _other_side(dollars):
    """A bid on one side is an ask on the other at one dollar minus it: a NO bid at 0.3700 is a YES ask at 0.6300."""
    return str((Decimal(1) - Decimal(dollars)).quantize(CENT))


def _floor_size(size):
    return int(Decimal(str(size)).to_integral_value(rounding=ROUND_FLOOR))


def book_top(book, side, kind):
    """One side's best price in the book as ``(dollars, whole cents, size)``, or None when that side is empty.

    A bid is that side's own best bid, rounded down; an ask is one dollar minus the other side's best bid, rounded
    up, and its size is that bid's size."""
    if kind == "bid":
        levels = book.get(f"{side}_bids") or []
        if not levels:
            return None
        dollars = str(levels[0][1])
        return dollars, dollars_to_cents_down(dollars), float(levels[0][2])
    levels = book.get(f"{'no' if side == 'yes' else 'yes'}_bids") or []
    if not levels:
        return None
    dollars = _other_side(levels[0][1])
    return dollars, dollars_to_cents_up(dollars), float(levels[0][2])


def _listed(row):
    return {**{field: row.get(field) for field in LISTED_FIELDS}, "ts_ms": row.get("ts_ms")}


def quote_from_book(row, book):
    """The market row priced from its order book. Kalshi's listed quote trails the book by seconds in a fast market,
    so the row's prices and top sizes come from the book and the listed ones are kept under ``listed`` to show the
    gap. An empty side is None, never 0 or 100."""
    priced = dict(row, quote_source="book", quote_ts_ms=book.get("ts_ms"), listed=_listed(row))
    for side in ("yes", "no"):
        for kind in ("bid", "ask"):
            top = book_top(book, side, kind)
            priced[f"{side}_{kind}_dollars"] = top[0] if top else None
            priced[f"{side}_{kind}_cents"] = top[1] if top else None
            priced[f"{side}_{kind}_size"] = _floor_size(top[2]) if top else None
    return priced


def listed_quote(row):
    """A market row priced from Kalshi's listed quote, said so: there is no fresh book for it."""
    return dict(row, quote_source="list", quote_ts_ms=row.get("ts_ms"), listed=_listed(row))


def _ask_units(text):
    if text is None or not str(text).strip():
        return None
    value = Decimal(str(text))
    return value if 0 < value < 1 else None


def list_lag(row):
    """Listed ask minus book ask per side, in whole cents (signed; None when either is missing or the row is not
    priced from a book)."""
    gaps = {"yes_ask_gap_c": None, "no_ask_gap_c": None}
    if not row or row.get("quote_source") != "book":
        return gaps
    listed = row.get("listed") or {}
    for side in ("yes", "no"):
        then, now = _ask_units(listed.get(f"{side}_ask_dollars")), _ask_units(row.get(f"{side}_ask_dollars"))
        if then is not None and now is not None:
            gaps[f"{side}_ask_gap_c"] = int(((then - now) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return gaps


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
