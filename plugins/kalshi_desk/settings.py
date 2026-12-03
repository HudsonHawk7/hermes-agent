"""Named Kalshi settings. The name is what the pane shows.

A NULL paper setting reads as its starting value (``starting_value``); a NULL mode reads as paper; a NULL read
address is the real one. Nothing here invents a key or a live switch. The one way a setting is written from the
desk is ``write_setting``, through Hermes's own config writer.
"""
from __future__ import annotations

import contextlib
import io
import threading

from .errors import KalshiError

SECTION = "kalshi"

LIVE_ORDERS = "live_orders_enabled"
PAPER_CASH = "paper_cash_usd"
API_KEY_ID = "api_key_id"
PRIVATE_KEY = "private_key"
LEDGER_PATH = "ledger_path"
PAPER_MAX = "paper_max_contracts"
FEE_RATE = "fee_rate"
POLL_SECONDS = "poll_seconds"
OPENING_ENABLED = "opening_limits_enabled"
OPENING_WITHIN = "opening_place_within_seconds"
OPENING_LIVE = "opening_live_armed"
OPENING_SERIES = "opening_series"
OPENING_SIDE = "opening_side"
OPENING_MAX_PRICE_CENTS = "opening_max_price_cents"
OPENING_CONTRACTS = "opening_contracts"
OPENING_MAX_MARKETS = "opening_max_markets_per_day"
OPENING_DAILY_CAP = "opening_daily_dollar_cap"
MODE = "mode"
PUBLIC_BASE_URL = "public_base_url"
SPOT_REST_URL = "spot_rest_url"
SPOT_STREAM_URL = "spot_stream_url"
WATCHLIST = "watchlist"

MODES = ("paper", "live")
DEFAULT_MODE = "paper"
# What a NULL paper setting reads as: the desk works out of the box on these, and saving the three fields replaces
# them. The fee rate is the published schedule's (fees.SCHEDULE_TAKER_RATE); it is looked up there, not copied.
STARTING_CASH_USD = 100
STARTING_MAX_CONTRACTS = 50

SECRET_API_KEY_ID = "KALSHI_API_KEY_ID"
SECRET_PRIVATE_KEY = "KALSHI_PRIVATE_KEY"

# Shown in the pane and in tool answers. These are the names the card uses.
NAMED = {
    LIVE_ORDERS: f"{SECTION}.{LIVE_ORDERS}",
    PAPER_CASH: f"{SECTION}.{PAPER_CASH}",
    API_KEY_ID: f"{SECTION}.{API_KEY_ID}",
    PRIVATE_KEY: f"{SECTION}.{PRIVATE_KEY}",
    LEDGER_PATH: f"{SECTION}.{LEDGER_PATH}",
    PAPER_MAX: f"{SECTION}.{PAPER_MAX}",
    FEE_RATE: f"{SECTION}.{FEE_RATE}",
    POLL_SECONDS: f"{SECTION}.{POLL_SECONDS}",
    OPENING_ENABLED: f"{SECTION}.{OPENING_ENABLED}",
    OPENING_WITHIN: f"{SECTION}.{OPENING_WITHIN}",
    OPENING_LIVE: f"{SECTION}.{OPENING_LIVE}",
    OPENING_SERIES: f"{SECTION}.{OPENING_SERIES}",
    OPENING_SIDE: f"{SECTION}.{OPENING_SIDE}",
    OPENING_MAX_PRICE_CENTS: f"{SECTION}.{OPENING_MAX_PRICE_CENTS}",
    OPENING_CONTRACTS: f"{SECTION}.{OPENING_CONTRACTS}",
    OPENING_MAX_MARKETS: f"{SECTION}.{OPENING_MAX_MARKETS}",
    OPENING_DAILY_CAP: f"{SECTION}.{OPENING_DAILY_CAP}",
    MODE: f"{SECTION}.{MODE}",
    PUBLIC_BASE_URL: f"{SECTION}.{PUBLIC_BASE_URL}",
    SPOT_REST_URL: f"{SECTION}.{SPOT_REST_URL}",
    SPOT_STREAM_URL: f"{SECTION}.{SPOT_STREAM_URL}",
    WATCHLIST: f"{SECTION}.{WATCHLIST}",
}


def starting_value(key):
    """The value a NULL paper setting reads as."""
    if key == FEE_RATE:
        from .fees import SCHEDULE_TAKER_RATE
        return SCHEDULE_TAKER_RATE
    return {PAPER_CASH: STARTING_CASH_USD, PAPER_MAX: STARTING_MAX_CONTRACTS}[key]


def paper_value(cfg, key):
    """The stored paper setting, or its starting value when NULL."""
    value = raw(cfg, key)
    return starting_value(key) if value is None else value


def saved_endpoints(cfg):
    """The three read addresses as saved (None when NULL), keyed the way ``public.endpoints_from`` takes them."""
    return {"public_base": raw(cfg, PUBLIC_BASE_URL), "spot_rest": raw(cfg, SPOT_REST_URL),
            "spot_stream": raw(cfg, SPOT_STREAM_URL)}


def setting_name(key):
    return NAMED[key]


def _section(cfg):
    if not isinstance(cfg, dict):
        return {}
    nested = cfg.get(SECTION)
    if isinstance(nested, dict):
        return nested
    return {}


def raw(cfg, key):
    """The stored value, or None when the key is missing. Blank is NULL."""
    section = _section(cfg)
    if key in section:
        value = section[key]
    elif f"{SECTION}.{key}" in cfg:
        value = cfg[f"{SECTION}.{key}"]
    else:
        return None
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return value


def is_null(cfg, key):
    return raw(cfg, key) is None


def presence(cfg, key, secret_reader=None, secret_name=None):
    """Whether a secret is set. Never returns the value."""
    if raw(cfg, key) is not None:
        return "set"
    if secret_reader is not None and secret_name:
        try:
            found = secret_reader(secret_name)
        except Exception:
            found = None
        if isinstance(found, str) and found.strip():
            return "set"
    return "NULL"


def paper_cash_cents(cfg):
    """The paper bankroll in integer cents: the set number, or the starting cash when NULL."""
    value = paper_value(cfg, PAPER_CASH)
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{setting_name(PAPER_CASH)} is set but not a number")
    text = str(value).strip()
    if not text:
        return None
    from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
    try:
        cents = (Decimal(text) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f"{setting_name(PAPER_CASH)} is set but not a number") from exc
    return int(cents)


# Hermes's config writers are CLI code and swap the process-wide streams while they print; the plugin host answers
# requests on threads, so one write at a time keeps a parallel request's reason out of another's answer.
_WRITE_LOCK = threading.Lock()


def write_setting(writer, name, text):
    """One setting through Hermes's own writer (what ``hermes config set`` runs).

    A refusal prints its reason to stderr and calls ``sys.exit(1)``; an unreadable config.yaml raises. Either
    would end the plugin host's request instead of answering it, so the reason becomes the answer."""
    stderr, stdout = io.StringIO(), io.StringIO()
    try:
        with _WRITE_LOCK, contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
            writer(name, text)
    except SystemExit:
        reason = stderr.getvalue().strip() or stdout.getvalue().strip() or "Hermes refused the write without saying why"
        raise KalshiError(409, f"{name} was not written: {reason.lstrip('✗ ').strip()}", field=name) from None
    except Exception as exc:  # a YAML, value or key error inside Hermes's writer is still "not written", named
        raise KalshiError(502, f"{name} was not written: {type(exc).__name__}: {exc}", field=name) from None


def unset_setting(unsetter, name):
    stderr, stdout = io.StringIO(), io.StringIO()
    try:
        with _WRITE_LOCK, contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
            unsetter(name)
    except SystemExit:
        reason = stderr.getvalue().strip() or stdout.getvalue().strip() or "Hermes refused the unset without saying why"
        raise KalshiError(409, f"{name} was not put back: {reason.lstrip('✗ ').strip()}", field=name) from None
    except Exception as exc:
        raise KalshiError(502, f"{name} was not put back: {type(exc).__name__}: {exc}", field=name) from None
