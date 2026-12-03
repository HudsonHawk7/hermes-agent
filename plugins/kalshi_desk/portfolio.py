"""One portfolio shape, whatever the account behind it.

``GET /portfolio`` answers ``build(cfg)``: today from the paper ledger and the feed's books; a live adapter returns
the same keys from Kalshi's account (README-widgets.md, "The portfolio shape"). Every price is the order book's when
the feed holds a book for that market, else the mark the last desk read wrote, and says which
(``mark_source`` / ``current_source``: ``book`` or ``list``; None when there is no price at all). A book the feed
marks stale (older than three reads, held up to 15 s) still prices a position, as it prices the market's /live row,
and the position says so with the book's age (``stale``, ``age_ms``).
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import fees, paper
from .markets import book_top

def _ms(moment):
    return round(moment.timestamp() * 1000)


def _cents_from_centicents(value):
    return None if value is None else fees.cents_from_centicents(value)


def _pct(part, whole):
    if part is None or not whole:
        return None
    return round(part * 100 / whole, 2)


def _book_price(books, ticker, side, kind):
    """The feed's book's whole-cent price (a bid rounded down, an ask up), or None."""
    book = books(ticker) if books else None
    top = book_top(book, side, kind) if book else None
    return top[1] if top and 1 <= top[1] <= 99 else None


def _titles(rows):
    names = {}
    for row in rows:
        if row.get("title") and row.get("ticker"):
            names[row["ticker"]] = row["title"]
    return names


def _positions(rows, books, day, titles):
    groups = {}
    for row in rows:
        held = paper.held_count(row)
        if held <= 0:
            continue
        key = f"{row['ticker']}:{row['side']}"
        group = groups.setdefault(key, {"key": key, "ticker": row["ticker"], "side": row["side"], "contracts": 0,
                                        "cost_cents": 0, "rows": [], "test_data": False, "opened_at": row["opened_at"]})
        group["contracts"] += held
        group["cost_cents"] += paper.held_cost(row)
        group["rows"].append(row)
        group["test_data"] = group["test_data"] or row.get("test_data") is True
    starts = (day or {}).get("start_marks") or {}
    out = []
    for group in groups.values():
        rows_here = group.pop("rows")
        mark = _book_price(books, group["ticker"], group["side"], "bid")
        source = "book" if mark is not None else None
        book = books(group["ticker"]) if mark is not None else None
        stale = bool(book and book.get("stale") is True)
        if mark is None:
            last = next((row for row in reversed(rows_here) if row.get("mark_cents") is not None), None)
            if last is not None:
                mark, source = int(last["mark_cents"]), last.get("mark_source") or "list"
        held, cost = group["contracts"], group["cost_cents"]
        value = None if mark is None else mark * held
        unrealized = None if value is None else value - cost
        start = starts.get(group["key"])
        out.append(dict(group,
                        title=titles.get(group["ticker"]),
                        average_cents=round(cost / held, 2),
                        mark_cents=mark,
                        mark_source=source,
                        value_cents=value,
                        unrealized_cents=unrealized,
                        unrealized_pct=_pct(unrealized, cost),
                        day_start_mark_cents=start,
                        change_cents=None if mark is None or start is None else mark - int(start),
                        stale=stale,
                        age_ms=book.get("age_ms") if stale else None,
                        rows=[row["id"] for row in rows_here]))
    out.sort(key=lambda item: item["opened_at"], reverse=True)
    return out


def _orders(rows, books, titles):
    out = []
    for row in rows:
        if not paper.resting(row):
            continue
        selling = paper.is_sell(row)
        kind = "bid" if selling else "ask"
        current = _book_price(books, row["ticker"], row["side"], kind)
        source = "book" if current is not None else None
        if current is None and row.get("quote_cents") is not None:
            current, source = int(row["quote_cents"]), row.get("quote_source") or "list"
        out.append({
            "id": row["id"],
            "ticker": row["ticker"],
            "title": titles.get(row["ticker"]),
            "action": row.get("action"),
            "side": row["side"],
            "filled": int(row.get("filled") or 0),
            "contracts": int(row["contracts"]),
            "limit_cents": int(row["limit_cents"]),
            "current_cents": current,
            "current_kind": kind,
            "current_source": source,
            "cash_held_cents": int(row.get("reserved_cents") or 0),
            "fees_cents": int(row.get("fee_cents") or 0),
            "placed_at": row.get("opened_at"),
            "expires": {"kind": "market_close", "at": row.get("market_close")},
            "note": row.get("note"),
            "edits": len(row.get("edits") or []),
            "test_data": row.get("test_data") is True,
        })
    out.sort(key=lambda item: item["placed_at"] or "", reverse=True)
    return out


def _event(row, titles, kind, at, n, **fields):
    return dict({"id": f"{row['id']}:{kind}:{n}", "order_id": row["id"], "at": at, "kind": kind,
                 "action": row.get("action"), "side": row.get("side"), "ticker": row.get("ticker"),
                 "title": titles.get(row.get("ticker")), "contracts": None, "price_cents": None, "fee_cents": None,
                 "fee_centicents": None, "pnl_cents": None, "result": None, "reason": None,
                 "test_data": row.get("test_data") is True}, **fields)


def _history(rows, titles):
    """Every fill, sale, close, settlement, cancel, expiry and edit, newest first."""
    out = []
    for row in rows:
        selling = paper.is_sell(row)
        for n, fill in enumerate(row.get("fills") or []):
            if not isinstance(fill, dict):
                continue
            extra = {"pnl_cents": row.get("pnl_cents")} if selling else {}
            out.append(_event(row, titles, "sell" if selling else "fill", fill.get("at"), n,
                              contracts=fill.get("contracts"), price_cents=fill.get("price_cents"),
                              fee_centicents=fill.get("fee_centicents"),
                              fee_cents=_cents_from_centicents(fill.get("fee_centicents")), **extra))
        close = row.get("close")
        if isinstance(close, dict):
            out.append(_event(row, titles, "close", close.get("at"), 0, contracts=close.get("contracts"),
                              price_cents=close.get("price_cents"), fee_centicents=close.get("fee_centicents"),
                              fee_cents=_cents_from_centicents(close.get("fee_centicents")),
                              pnl_cents=row.get("pnl_cents")))
        if row.get("status") == "settled":
            out.append(_event(row, titles, "settle", row.get("settled_at"), 0,
                              contracts=paper.held_count(dict(row, status="filled")), result=row.get("result"),
                              price_cents=100 if row.get("result") == row.get("side") else 0,
                              pnl_cents=row.get("pnl_cents")))
        if row.get("cancelled_at"):
            out.append(_event(row, titles, "cancel", row["cancelled_at"], 0, contracts=row.get("cancelled_contracts"),
                              price_cents=row.get("limit_cents"), reason=row.get("cancel_reason")))
        if row.get("status") == "expired" and row.get("expired_at"):
            out.append(_event(row, titles, "expire", row["expired_at"], 0,
                              contracts=int(row["contracts"]) - int(row.get("filled") or 0),
                              price_cents=row.get("limit_cents"), reason=row.get("note")))
        for n, change in enumerate(row.get("edits") or []):
            out.append(_event(row, titles, "edit", change.get("at"), n, contracts=change["contracts"][1],
                              price_cents=change["limit_cents"][1], edit=change))
    out.sort(key=lambda item: (item["at"] or "", item["id"]), reverse=True)
    return out


def build(cfg, now=None, books=None, mode="paper"):
    """The portfolio as one shape. ``books(ticker)`` is the feed's fresh book or None (memory only, no read)."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    path, cash = paper.require_paper(cfg)
    ledger = paper.load_ledger(path)
    rows = ledger.get("placements") or []
    totals = paper.summary(ledger, cash)
    day = (ledger.get("days") or {}).get(paper._day(moment))
    titles = _titles(rows)
    positions = _positions(rows, books, day, titles)
    marked = [item for item in positions if item["value_cents"] is not None]
    positions_value = sum(item["value_cents"] for item in marked)
    unrealized = sum(item["unrealized_cents"] for item in marked) if marked else (0 if not positions else None)
    value = totals["cash_left_cents"] + totals["reserved_cents"] + positions_value
    start = (day or {}).get("start_equity_cents")
    change = None if start is None else value - int(start)
    notes = []
    unmarked = len(positions) - len(marked)
    if unmarked:
        notes.append(f"{unmarked} position{'s have' if unmarked != 1 else ' has'} no bid to mark to; "
                     f"{'they count' if unmarked != 1 else 'it counts'} as $0.00 in the value.")
    if start is None:
        notes.append("Nothing has been booked today yet, so there is no change today to show.")
    return {
        "mode": mode,
        "source": "paper",
        "as_of_ms": _ms(moment),
        "summary": {
            "value_cents": value,
            "cash_cents": totals["cash_left_cents"],
            "positions_value_cents": positions_value,
            "reserved_cents": totals["reserved_cents"],
            "change_today_cents": change,
            "change_today_pct": _pct(change, int(start)) if start is not None else None,
            "change_today_since": (day or {}).get("start_at") if start is not None else None,
            "day_start_value_cents": start,
            "unrealized_cents": unrealized,
            "unrealized_pct": _pct(unrealized, sum(item["cost_cents"] for item in marked)),
            "realized_cents": totals["realized_cents"],
            "fees_paid_cents": totals["fees_cents"],
            "starting_cash_cents": totals["cash_cents"],
            "before_fees": totals["before_fees"],
        },
        "positions": positions,
        "orders": _orders(rows, books, titles),
        "history": _history(rows, titles),
        "notes": notes,
    }
