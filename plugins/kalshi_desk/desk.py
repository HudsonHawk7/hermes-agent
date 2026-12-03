"""One desk snapshot: public markets, the read, the paper book, the locked ticket."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import opening
from .errors import KalshiError
from .markets import bars_from, markets_from
from .public import SERIES, PublicClient
from .research import write_read
from .settings import (
    API_KEY_ID,
    LIVE_ORDERS,
    POLL_SECONDS,
    PRIVATE_KEY,
    is_null,
    raw,
    setting_name,
)

CT = ZoneInfo("America/Chicago")
LAG = "Public prices can lag the book by a few seconds. No key."
KEY_NOT_SHOWN = "not shown here"
KEY_STORE_LABEL = "Kalshi API key id (desk key store)"
PRIVATE_KEY_STORE_LABEL = "Kalshi private key (desk key store)"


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


def load_bars(client, market, now):
    opened = market.get("open_time")
    if not opened:
        return []
    start = datetime.fromisoformat(opened.replace("Z", "+00:00"))
    body = client.get_json(
        f"/series/{SERIES}/markets/{market['ticker']}/candlesticks",
        {
            "start_ts": int(start.timestamp()),
            "end_ts": int(now.timestamp()),
            "period_interval": 1,
        },
    )
    return bars_from(body)


def snapshot(cfg, client=None, now=None, key_presence=None, run_opening=True, writable=False):
    """One read of everything the pane draws. ``writable`` says whether this host can write settings, so the
    pane knows whether to offer the paper setup door."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    reader = client or PublicClient()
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
    from .paper import apply_quotes, book, expire_at_close, settle_due, setup_view
    paper_activity = None
    paper_error = None
    if book(cfg).get("on"):
        # a corrupt stored fee rate (or any named refusal) is said on the Paper tab; it never blanks the desk
        try:
            expire_at_close(cfg, opened + settled, now=moment)
            apply_quotes(cfg, opened, now=moment)
            paper_activity = settle_due(cfg, reader, known=opened + settled, now=moment)
        except KalshiError as exc:
            paper_error = str(exc)
    opening_result = None
    if run_opening and opened:
        opening_result = opening.tick(cfg, opened, now=moment)
    return {
        "series": SERIES,
        "snapshot_time": moment.isoformat(),
        "snapshot_label": _ct_label(moment),
        "timezone": str(CT),
        "lag": LAG,
        "poll_seconds": raw(cfg, POLL_SECONDS),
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
        "ticket": ticket(cfg, key_presence),
    }
