"""One desk snapshot: public markets, the read, the paper book, the locked ticket."""
from __future__ import annotations

import functools
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import opening
from .errors import KalshiError
from .markets import bars_from, clean_ticker, listed_quote, market_view, markets_from, quote_from_book
from .public import ENDPOINT_SETTINGS, REAL_ENDPOINTS, SERIES, PublicClient, endpoints_from
from .research import write_read
from .series import SERIES_SETTING, configured as configured_series
from .watchlist import view as watchlist_view
from .settings import (
    API_KEY_ID,
    DEFAULT_MODE,
    LIVE_ORDERS,
    MODE,
    MODES,
    POLL_SECONDS,
    PRIVATE_KEY,
    is_null,
    raw,
    saved_endpoints,
    setting_name,
    write_setting,
)

CT = ZoneInfo("America/Chicago")
# Whether Live can be chosen is the owner's desk route's answer (live_desk.live_mode: a connected key for the
# configured Kalshi). Every other caller (a bot's desk, an agent tool) cannot see the key store and gets this.
LIVE_OWNER_ONLY = "Live trading is only on the owner's desk."
LAG = "Public prices can lag the book by a few seconds. No key."
KEY_NOT_SHOWN = "not shown here"
KEY_STORE_LABEL = "Kalshi API key id (desk key store)"
PRIVATE_KEY_STORE_LABEL = "Kalshi private key (desk key store)"
POLL_DEFAULT_SECONDS = 10
HELD_BATCH = 100
LIST_PAGE = 200
LIST_PAGES = 5
SETTLED_SHOWN = 10
# Kalshi sorts a settled list newest first only when it is bounded by min_settled_ts; a week always holds the last 10.
SETTLED_WINDOW = timedelta(days=7)
LIST_BUDGET_SECONDS = 8.0
HISTORY_DEFAULT_MINUTES = 60
HISTORY_MAX_MINUTES = 300


@functools.lru_cache(maxsize=32)
def _owner_of(home_text):
    from hermes_constants import profile_name_for_home
    return profile_name_for_home(home_text) or Path(home_text).name


def owner_name(home=None):
    """The profile this host serves: its folder name under ``profiles/``, ``default`` for the root home."""
    if home is None:
        from hermes_constants import get_hermes_home
        home = get_hermes_home()
    return _owner_of(str(home))


def _ct_label(moment):
    text = moment.astimezone(CT).strftime("%I:%M %p CT")
    return text[1:] if text.startswith("0") else text


def ticket(cfg, key_presence=None):
    """Drawn and locked. ``key_presence`` is the key store's own "set" / "not set" answer, passed in only by the
    owner's desk route; every other caller (agent tools, a bot's desk) gets ``KEY_NOT_SHOWN``. config.yaml is not
    a key source: a leftover ``kalshi.api_key_id`` / ``kalshi.private_key`` there is ignored and only flagged."""
    shown = key_presence if isinstance(key_presence, dict) else {}
    live_null = is_null(cfg, LIVE_ORDERS)
    return {
        "locked": True,
        "place_enabled": False,
        "live_orders_enabled": None if live_null else "set",
        "live_setting": setting_name(LIVE_ORDERS),
        "live_message": (
            f"{setting_name(LIVE_ORDERS)} is NULL. Real orders are off."
            if live_null
            else f"{setting_name(LIVE_ORDERS)} is set. The ticket stays locked in v1."
        ),
        "api_key_id": shown.get("api_key_id") or KEY_NOT_SHOWN,
        "private_key": shown.get("private_key") or KEY_NOT_SHOWN,
        "api_key_setting": KEY_STORE_LABEL,
        "private_key_setting": PRIVATE_KEY_STORE_LABEL,
        "config_key_ignored": raw(cfg, API_KEY_ID) is not None or raw(cfg, PRIVATE_KEY) is not None,
        "shown": False,
    }


def load_markets(client, series=SERIES):
    opened = markets_from(client.get_json("/markets", {"series_ticker": series, "status": "open", "limit": 5}))
    settled = markets_from(client.get_json("/markets", {"series_ticker": series, "status": "settled", "limit": 5}))
    return opened, settled


def _candles(client, series, ticker, start, end):
    body = client.get_json(
        f"/series/{series}/markets/{ticker}/candlesticks",
        {
            "start_ts": int(start.timestamp()),
            "end_ts": int(end.timestamp()),
            "period_interval": 1,
        },
    )
    return bars_from(body)


def load_bars(client, market, now):
    opened = market.get("open_time")
    if not opened:
        return []
    start = datetime.fromisoformat(opened.replace("Z", "+00:00"))
    return _candles(client, SERIES, market["ticker"], start, now)


def _time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def load_held(client, tickers):
    """The held markets the desk has not read yet, in batches of ``HELD_BATCH`` tickers per ``GET /markets``.
    ``(markets, errors)``: a batch that fails is named and the batches that did load are kept."""
    found, errors = [], []
    starts = range(0, len(tickers), HELD_BATCH)
    for number, start in enumerate(starts, 1):
        chunk = tickers[start:start + HELD_BATCH]
        try:
            found.extend(markets_from(client.get_json("/markets", {"tickers": ",".join(chunk)})))
        except (KalshiError, ValueError) as exc:
            errors.append(f"batch {number} of {len(starts)}: {exc}")
    return found, errors


def _priced(markets, books):
    """Each row priced from the feed's fresh book for it when there is one, else from its listed quote, said so."""
    out = []
    for market in markets:
        book = books(market["ticker"]) if books else None
        out.append(quote_from_book(market, book) if book else listed_quote(market))
    return out


def _paper_pass(cfg, reader, opened, settled, moment, books=None, test_data=False):
    """Fill, mark, expire and settle every held row, on any series. ``(activity, error sentence or None)``. Only a
    row priced from a fresh book (``books``: ticker -> book or None) fills; the rest mark to the listed bid."""
    from .paper import apply_quotes, expire_at_close, held_tickers, settle_due
    errors = []
    loaded = {market["ticker"] for market in opened + settled}
    try:
        missing = [ticker for ticker in held_tickers(cfg) if ticker not in loaded]
    except KalshiError as exc:
        return None, str(exc)
    held = []
    if missing:
        held, failed = load_held(reader, missing)
        if failed:
            # settle_due still asks for each due row by ticker, so a failed batch only costs this read's marks
            errors.append(f"The held markets could not be read: {'; '.join(failed)}.")
    known = opened + settled + held
    activity = None
    try:
        expire_at_close(cfg, known, now=moment)
        apply_quotes(cfg, _priced(known, books), now=moment, test_data=test_data)
        activity = settle_due(cfg, reader, known=known, now=moment)
    except KalshiError as exc:
        errors.insert(0, str(exc))
    return activity, " ".join(errors) or None


def live_elsewhere(here, owner_desk):
    """Live on a desk that is not the owner's: not available, and the reason names the desk it is on and this one."""
    return {"available": False, "reason": f"Live trading is on {owner_desk}'s desk. You are on {here}'s.",
            "owner_desk": owner_desk, "here": here}


def modes(live=None):
    """Every mode with ``available`` and, when not, ``reason``. ``live`` is the owner's desk route's answer for Live
    (with the environment and caps a Live click must name); without it Live is not available here."""
    live = live if isinstance(live, dict) else {"available": False, "reason": LIVE_OWNER_ONLY}
    available = live.get("available") is True
    reason = None if available else live.get("reason") or LIVE_OWNER_ONLY
    return {"paper": {"available": True, "reason": None},
            "live": {**live, "available": available, "reason": reason}}


def mode_view(cfg, live=None):
    """``(mode in use, note or None)``. NULL is paper; a mode this desk cannot run now is named and paper is used."""
    value = raw(cfg, MODE)
    if value is None:
        return DEFAULT_MODE, None
    text = str(value).strip().lower()
    if text not in MODES:
        return DEFAULT_MODE, f"{setting_name(MODE)} is {str(value)[:40]!r}, not paper or live; the desk is on paper."
    shown = modes(live)
    if not shown[text]["available"]:
        return DEFAULT_MODE, f"{setting_name(MODE)} is {text}, but {shown[text]['reason']} The desk is on paper."
    return text, None


def set_mode(cfg, body, writer, live=None):
    """``POST /mode`` on a desk that is not the owner's: paper only (the owner's desk goes through
    ``live_desk.set_mode``, where choosing Live arms and choosing Paper disarms). ``live`` is this desk's Live
    answer (``live_elsewhere``), whose reason a Live click is refused with."""
    wanted = body.get("mode") if isinstance(body, dict) else None
    if wanted not in MODES:
        raise KalshiError(400, "mode must be paper or live", field=setting_name(MODE))
    if wanted == "live":
        reason = modes(live)["live"]["reason"]
        raise KalshiError(403, f"{reason} The desk stays on paper.", field=setting_name(MODE))
    current, _note = mode_view(cfg, live)
    if wanted == current and (raw(cfg, MODE) is None or str(raw(cfg, MODE)).strip().lower() == wanted):
        return {"mode": wanted, "written": []}
    if writer is None:
        raise KalshiError(409, f"this Hermes cannot write settings from the desk; {setting_name(MODE)} stays as it is",
                          field=setting_name(MODE))
    write_setting(writer, setting_name(MODE), wanted)
    return {"mode": wanted, "written": [setting_name(MODE)]}


def endpoint_notes(cfg, in_use):
    """Sentences about where the desk reads from: a saved address it refused, and a saved address that differs from
    the one in use (the feed reads its addresses once, so a change waits for a gateway restart)."""
    saved, notes = endpoints_from(saved_endpoints(cfg))
    for key in REAL_ENDPOINTS:
        if saved[key] != in_use[key]:
            notes.append(f"kalshi.{ENDPOINT_SETTINGS[key]} is saved as {saved[key]}, but the desk reads from "
                         f"{in_use[key]} until the gateway restarts.")
    return notes


def snapshot(cfg, client=None, now=None, key_presence=None, run_opening=True, writable=False, owner=None,
             books=None, endpoints=None, live_mode=None):
    """One read of everything the pane draws. ``writable`` says whether this host can write settings, so the
    pane knows whether to offer the paper values' Change. ``books`` (ticker -> the feed's fresh book or None) is what
    a resting paper limit may fill from; ``endpoints`` is where the feed reads from (the saved ones when None)."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    in_use = endpoints or endpoints_from(saved_endpoints(cfg))[0]
    reader = client or PublicClient(base=in_use["public_base"], spot_url=in_use["spot_rest"])
    spot_amount = None
    spot_error = None
    try:
        spot_amount = reader.spot()["amount"]
    except KalshiError as exc:
        spot_error = str(exc)
    # a public read that fails is named on the Markets tab; the paper book, its door and the locked ticket still
    # draw, so a Kalshi hiccup never leaves the desk blank
    markets_error = None
    try:
        opened, settled = load_markets(reader)
    except (KalshiError, ValueError) as exc:
        opened, settled, markets_error = [], [], str(exc)
    selected = opened[0] if opened else (settled[0] if settled else None)
    bars = []
    bars_error = None
    if selected and selected.get("status") != "settled":
        try:
            bars = load_bars(reader, selected, moment)
        except KalshiError as exc:
            bars_error = str(exc)
    read = write_read(selected, spot_amount, settled, bars) if selected else "No open market in this read."
    from .paper import book, ledger_path, setup_view
    paper_activity = None
    paper_error = None
    # a ledger not written yet holds nothing to fill, mark or settle: opening the desk writes no file
    if Path(ledger_path(cfg)).is_file():
        # a corrupt stored fee rate (or any named refusal) is said on the Paper tab; it never blanks the desk
        paper_activity, paper_error = _paper_pass(cfg, reader, opened, settled, moment, books=books,
                                                  test_data=bool(in_use.get("test_data")))
    opening_result = None
    if run_opening and opened:
        opening_result = opening.tick(cfg, opened, now=moment)
    mode, mode_note = mode_view(cfg, live_mode)
    notes = ([mode_note] if mode_note else []) + endpoint_notes(cfg, in_use)
    return {
        "mode": mode,
        "modes": modes(live_mode),
        "endpoints": dict(in_use),
        "notes": notes,
        "series": SERIES,
        "snapshot_time": moment.isoformat(),
        "snapshot_label": _ct_label(moment),
        "timezone": str(CT),
        "lag": LAG,
        "owner": owner if owner is not None else owner_name(),
        "poll_seconds": raw(cfg, POLL_SECONDS),
        "poll_default_seconds": POLL_DEFAULT_SECONDS,
        "poll_setting": setting_name(POLL_SECONDS),
        "open": opened,
        "settled": settled,
        "markets_error": markets_error,
        "selected": selected,
        "spot": spot_amount,
        "spot_error": spot_error,
        "bars": bars,
        "bars_error": bars_error,
        "read": read,
        "paper": book(cfg),
        "paper_activity": paper_activity,
        "paper_error": paper_error,
        "paper_setup": setup_view(cfg, writable),
        "opening": opening.status(cfg, now=moment),
        "opening_tick": opening_result,
        "watchlist": watchlist_view(cfg),
        "ticket": ticket(cfg, key_presence),
    }


# ---- the canvas: series, events and one market's history -------------------------------------------------------

_LATEST = datetime.max.replace(tzinfo=UTC)


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _by_strike(market):
    """Strike ascending; an open-below bracket (cap only) first, an open-above line after the bracket it starts."""
    low, high = _number(market.get("line")), _number(market.get("cap"))
    return (float("-inf") if low is None else low, float("inf") if high is None else high, market["ticker"])


def _by_close(market):
    return (_time(market.get("close_time")) or _LATEST, market["ticker"])


def _event_view(row):
    ticker = row.get("event_ticker") if isinstance(row, dict) else None
    if not isinstance(ticker, str) or not ticker.strip():
        raise ValueError("events payload has an event with no event_ticker")

    def text(key):
        value = row.get(key)
        return str(value).strip() or None if value is not None else None

    return {"event_ticker": ticker.strip(), "title": text("title"), "sub_title": text("sub_title"),
            "close_time": text("strike_date")}


def open_events(client, series):
    body = client.get_json("/events", {"series_ticker": series, "status": "open"})
    rows = body.get("events") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise ValueError("events payload has no events list")
    events = [_event_view(row) for row in rows]
    return sorted(events, key=lambda item: (_time(item["close_time"]) or _LATEST, item["event_ticker"]))


def _paged_markets(client, query):
    """Every market a filtered ``GET /markets`` lists, following Kalshi's cursor. ``(rows, more_left)``."""
    rows, cursor = [], None
    for _page in range(LIST_PAGES):
        page_query = dict(query, limit=LIST_PAGE)
        if cursor:
            page_query["cursor"] = cursor
        body = client.get_json("/markets", page_query)
        page = markets_from(body)
        rows.extend(page)
        cursor = body.get("cursor") if isinstance(body.get("cursor"), str) else None
        if not cursor or len(page) < LIST_PAGE:
            return rows, False
    return rows, True


def _open_markets(reader, series, event, out, errors):
    try:
        events = open_events(reader, series)
    except (KalshiError, ValueError) as exc:
        events = []
        errors.append(f"The events of {series} could not be read: {exc}.")
    if events:
        tickers = [item["event_ticker"] for item in events]
        wanted = event.strip() if isinstance(event, str) and event.strip() else None
        chosen = wanted if wanted in tickers else tickers[0]
        if wanted and wanted not in tickers:
            errors.append(f"{wanted[:60]} is not an open event of {series}; showing {chosen}.")
        rows, more = _paged_markets(reader, {"event_ticker": chosen})
        # an event the pane named stays selected whatever it holds; an unnamed one with a single market is a
        # 15-minute window, listed below with its siblings by close time
        if len(rows) > 1 or chosen == wanted:
            out["events"], out["selected_event"] = events, chosen
            out["open"] = sorted(rows, key=_by_strike)
            if not rows:
                errors.append(f"{chosen} has no open markets.")
            if more:
                out["partial"] = True
                errors.append(f"{chosen} lists more than {len(rows)} markets; showing the first {len(rows)}.")
            return
    # one market per event (a 15-minute window is its own event) or no events at all: the series' open markets
    rows, more = _paged_markets(reader, {"series_ticker": series, "status": "open"})
    out["open"] = sorted(rows, key=_by_close)
    if more:
        out["partial"] = True
        errors.append(f"{series} lists more than {len(rows)} open markets; showing the first {len(rows)}.")


class _OutOfTime(Exception):
    """The list's time budget ran out before this read."""


class _Budget:
    """One deadline over every read of a list request: each read waits at most what is left of it."""

    def __init__(self, reader, seconds, clock):
        self._reader, self._clock = reader, clock
        self._deadline = clock() + seconds

    def _timeout(self):
        left = self._deadline - self._clock()
        if left <= 0:
            raise _OutOfTime
        return min(left, getattr(self._reader, "timeout", left))

    def get_json(self, path, query=None):
        return self._reader.get_json(path, query, timeout=self._timeout())

    def spot(self):
        return self._reader.spot(timeout=self._timeout())


def markets_list(cfg, client=None, series=None, event=None, now=None, clock=None):
    """The canvas's market picker: the configured series, the selected series' open events, the selected event's
    markets by strike (or the series' open markets by close time), the last settled ones, and spot. A failed read
    is a sentence in ``error``; whatever did load is still returned. Every read shares one ``LIST_BUDGET_SECONDS``
    budget, so a slow Kalshi holds the request that long at most. ``partial`` is True when ``open`` may lack markets
    Kalshi has open (a read failed or ran out of time, or Kalshi lists more than one read takes): a market missing from
    a partial list has not ended, and the pane keeps it picked."""
    moment = now or datetime.now(UTC)
    reader = _Budget(client or PublicClient(), LIST_BUDGET_SECONDS, clock or time.monotonic)
    listed, series_error = configured_series(cfg)
    errors = [series_error] if series_error else []
    names = [item["ticker"] for item in listed]
    chosen = series.strip() if isinstance(series, str) and series.strip() else names[0]
    out = {"series": listed, "selected_series": None, "events": [], "selected_event": None,
           "open": [], "settled": [], "spot": {"price": None}, "error": None, "partial": False}
    try:
        _list_reads(reader, names, chosen, event, moment, out, errors)
    except _OutOfTime:
        out["partial"] = True
        errors.append(f"Kalshi is slow: the list stopped reading at its {LIST_BUDGET_SECONDS:g} s budget; "
                      "showing what loaded.")
    out["error"] = " ".join(errors) or None
    return out


def _list_reads(reader, names, chosen, event, moment, out, errors):
    try:
        out["spot"] = {"price": reader.spot()["amount"]}
    except KalshiError as exc:
        errors.append(f"BTC spot could not be read: {exc}.")
    if chosen not in names:
        errors.append(f"{chosen[:40]} is not one of the desk's series ({SERIES_SETTING}: {', '.join(names)}).")
        out["partial"] = True
        return
    out["selected_series"] = chosen
    try:
        _open_markets(reader, chosen, event, out, errors)
    except (KalshiError, ValueError) as exc:
        out["partial"] = True
        errors.append(f"The open markets of {chosen} could not be read: {exc}.")
    try:
        settled = markets_from(reader.get_json("/markets", {
            "series_ticker": chosen, "status": "settled", "limit": SETTLED_SHOWN,
            "min_settled_ts": int((moment - SETTLED_WINDOW).timestamp())}))
        out["settled"] = sorted(settled, key=_by_close, reverse=True)[:SETTLED_SHOWN]
    except (KalshiError, ValueError) as exc:
        errors.append(f"The settled markets of {chosen} could not be read: {exc}.")


def history_minutes(value):
    if value is None:
        return HISTORY_DEFAULT_MINUTES
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= HISTORY_MAX_MINUTES:
        raise KalshiError(400, f"minutes must be a whole number from 1 to {HISTORY_MAX_MINUTES}", field="minutes")
    return value


def series_of(ticker):
    """Kalshi names a market ``<series>-<event suffix>-<market suffix>``; the candlestick path needs the series."""
    return ticker.split("-", 1)[0]


def market_history(cfg, ticker, minutes=None, client=None, now=None):
    """One market's last ``minutes`` of 1-minute bars (up to its close), and this profile's paper rows on it."""
    ticker = clean_ticker(ticker)
    span = history_minutes(minutes)
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    reader = client or PublicClient()
    market = market_error = None
    try:
        body = reader.get_json(f"/markets/{ticker}")
        market = market_view(body.get("market") or body)
    except (KalshiError, ValueError) as exc:
        market_error = f"{ticker} could not be read: {exc}."
    end, opened = moment, None
    if market:
        closes = _time(market.get("close_time"))
        end = closes if closes is not None and closes < moment else moment
        opened = _time(market.get("open_time"))
    start = end - timedelta(minutes=span)
    if opened is not None and opened > start:
        start = opened
    bars, bars_error = [], None
    try:
        bars = _candles(reader, series_of(ticker), ticker, start, end)
    except (KalshiError, ValueError) as exc:
        bars_error = str(exc)
    from .paper import book
    rows, rows_error = [], None
    try:
        rows = [row for row in book(cfg).get("placements") or [] if row.get("ticker") == ticker]
    except (KalshiError, ValueError, OSError) as exc:
        rows_error = f"The paper ledger could not be read: {exc}."
    return {"ticker": ticker, "market": market, "market_error": market_error, "bars": bars,
            "bars_error": bars_error, "rows": rows, "rows_error": rows_error}
