"""Search all of Kalshi: every open market, found by words.

Kalshi's public API has no text search over markets or events (its /search routes return category tags and sport
filters only). So the desk keeps an index of Kalshi's open events, each with its markets:
``GET /events?status=open&with_nested_markets=true&limit=200``, following the cursor for up to ``MAX_PAGES`` pages
(``MAX_PAGES`` x 200 events, within ``BUDGET_SECONDS``), and searches it in memory. The index is read again after
``INDEX_SECONDS``. A failed
read is said in words and not asked again for ``RETRY_SECONDS``, so a typing owner cannot hammer Kalshi; a 429 says
Kalshi is turning reads away. No key, GET only (``public.PublicClient``).

Each market of an event is its own result row, so a multi-outcome event (an election, a range ladder) lists every
outcome. Prices are Kalshi's listed quote (``quote_source: "list"``); a market opened on the desk is then priced from
its book like any other.
"""
from __future__ import annotations

import threading
import time

from .errors import KalshiError, UpstreamAnswer
from .markets import market_view

PAGE = 200
MAX_PAGES = 10
INDEX_SECONDS = 300.0
RETRY_SECONDS = 30.0
BUDGET_SECONDS = 10.0
READ_TIMEOUT = 5.0
MAX_RESULTS = 25
MIN_QUERY = 2
MAX_QUERY = 80
TRADING = ("active", "open")


def clean_query(text):
    """The words searched for: trimmed, 2 to 80 characters, lower case."""
    words = " ".join(str(text or "").split())
    if len(words) < MIN_QUERY:
        raise KalshiError(400, f"Type at least {MIN_QUERY} characters to search Kalshi.", field="q")
    if len(words) > MAX_QUERY:
        raise KalshiError(400, f"A search is at most {MAX_QUERY} characters.", field="q")
    return words.lower()


def _failure_words(exc):
    if isinstance(exc, UpstreamAnswer) and exc.answered == 429:
        return "Kalshi is turning reads away right now (429); search again in a minute."
    return f"Kalshi's list of open events could not be read ({exc})."


class SearchIndex:
    """One per process (``shared()``); the clock is injectable so tests age the index without waiting."""

    def __init__(self, clock=None):
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._building = threading.Lock()
        self._rows = None
        self._events = 0
        self._more = False
        self._built_at = None
        self._failed = None
        self._note = None

    def _stale(self, now):
        return self._built_at is None or now - self._built_at >= INDEX_SECONDS

    def _build(self, client):
        """Read Kalshi's open events, page by page. ``(rows, events, more_left, error or None)``: a page that fails
        after some loaded keeps what loaded and says so."""
        rows, events, cursor = [], 0, None
        deadline = self._clock() + BUDGET_SECONDS
        for _page in range(MAX_PAGES):
            query = {"status": "open", "with_nested_markets": "true", "limit": PAGE}
            if cursor:
                query["cursor"] = cursor
            left = deadline - self._clock()
            if left <= 0:
                if not events:
                    return None, 0, False, "Kalshi did not answer in time; search again in a moment."
                return rows, events, True, (f"Kalshi answered slowly, so the desk stopped reading at {events} events "
                                            f"after {BUDGET_SECONDS:g} s.")
            try:
                body = client.get_json("/events", query, timeout=min(left, READ_TIMEOUT))
                page = body.get("events")
                if not isinstance(page, list):
                    raise ValueError("the events answer has no events list")
            except (KalshiError, ValueError) as exc:
                if not events:
                    return None, 0, False, _failure_words(exc)
                return rows, events, True, f"{_failure_words(exc)} Searching the {events} events that loaded."
            for event in page:
                rows.extend(_event_rows(event))
            events += len(page)
            cursor = body.get("cursor") if isinstance(body.get("cursor"), str) else None
            if not cursor or len(page) < PAGE:
                return rows, events, False, None
        return rows, events, True, None

    def search(self, client, text):
        """Up to ``MAX_RESULTS`` open markets whose event or outcome words hold every word of ``text``, soonest
        close first."""
        words = clean_query(text).split()
        now = self._clock()
        # one index read at a time: a second search waits for it instead of paging Kalshi twice
        with self._building:
            with self._lock:
                failed = self._failed
                stale = self._stale(now)
            if failed is not None and now < failed[0]:
                raise KalshiError(503, failed[1], field="q")
            if stale:
                rows, events, more, note = self._build(client)
                with self._lock:
                    if rows is None:
                        self._failed = (now + RETRY_SECONDS, note)
                        raise KalshiError(503, note, field="q")
                    self._rows, self._events, self._more, self._built_at, self._failed = rows, events, more, now, None
                    self._note = note
            with self._lock:
                rows, events, more, built_at = self._rows, self._events, self._more, self._built_at
                note = self._note
        found = [row for row in rows if all(word in row["_words"] for word in words)]
        found.sort(key=lambda row: (row.get("close_time") or "9999", row["ticker"]))
        shown = [{key: value for key, value in row.items() if key != "_words"} for row in found[:MAX_RESULTS]]
        notes = [note] if note else []
        if more:
            notes.append(f"Kalshi lists more than {events} open events; the desk searches the first {events}.")
        return {
            "query": " ".join(words),
            "results": shown,
            "total": len(found),
            "shown": len(shown),
            "events_indexed": events,
            "index_age_s": round(now - built_at, 1),
            "notes": notes,
        }


def _event_rows(event):
    if not isinstance(event, dict):
        return []
    title = str(event.get("title") or "").strip()
    sub_title = str(event.get("sub_title") or "").strip()
    series = str(event.get("series_ticker") or "").strip()
    out = []
    for market in event.get("markets") or []:
        try:
            view = market_view(market)
        except ValueError:
            continue
        if str(view.get("status") or "").lower() not in TRADING:
            continue
        view = dict(view, event_title=title or None, event_sub_title=sub_title or None, series_ticker=series or None,
                    market_type=market.get("market_type"), quote_source="list")
        words = " ".join(str(part or "") for part in (title, sub_title, series, view["event_ticker"], view["ticker"],
                                                      view.get("yes_sub_title"), view.get("title")))
        view["_words"] = words.lower()
        out.append(view)
    return out


_SHARED = None
_SHARED_LOCK = threading.Lock()


def shared():
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            _SHARED = SearchIndex()
        return _SHARED
