"""Named Kalshi settings. NULL means off, and the name is what the pane shows.

Nothing here invents a cash balance, a key, or an on-switch. The one way a setting is written from the desk is
``write_setting``, through Hermes's own config writer.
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
LIVE_ORDER_CAP = "live_order_cap_usd"
LIVE_DAILY_CAP = "live_daily_cap_usd"

# API_KEY_ID / PRIVATE_KEY stay named only so the desk can refuse to write them to config.yaml and can say a
# leftover value there is ignored. The key itself lives in the encrypted key store (keystore.py), nowhere else.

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
    LIVE_ORDER_CAP: f"{SECTION}.{LIVE_ORDER_CAP}",
    LIVE_DAILY_CAP: f"{SECTION}.{LIVE_DAILY_CAP}",
}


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


def paper_cash_cents(cfg):
    """NULL stays NULL. A set number becomes integer cents. No default."""
    return _dollars_setting_cents(cfg, PAPER_CASH)


def live_orders_on(cfg):
    """True only for an explicit on: YAML ``true`` or the text "true". Anything else, NULL included, is off."""
    value = raw(cfg, LIVE_ORDERS)
    if value is True:
        return True
    return isinstance(value, str) and value.strip().lower() == "true"


def live_cap_cents(cfg, key):
    """A live dollar cap in integer cents, or None when NULL. There is no default cap. A cap is never rounded:
    one that is not whole cents, not a number, or not above $0 is refused by name, never read as "no limit"."""
    from decimal import Decimal, InvalidOperation
    value = raw(cfg, key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{setting_name(key)} is set but not a number")
    text = str(value).strip()
    if not text:
        return None
    try:
        cents = Decimal(text) * 100
    except InvalidOperation:
        raise ValueError(f"{setting_name(key)} is set but not a number") from None
    if not cents.is_finite():
        raise ValueError(f"{setting_name(key)} is set but not a number")
    if cents != cents.to_integral_value():
        raise ValueError(f"{setting_name(key)} must be whole cents (at most two decimals); {text} is not")
    if cents <= 0:
        raise ValueError(f"{setting_name(key)} must be more than $0")
    return int(cents)


def _dollars_setting_cents(cfg, key):
    value = raw(cfg, key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{setting_name(key)} is set but not a number")
    text = str(value).strip()
    if not text:
        return None
    from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"{setting_name(key)} is set but not a number") from exc
    if not amount.is_finite():
        raise ValueError(f"{setting_name(key)} is set but not a number")
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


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
