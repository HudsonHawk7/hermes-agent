"""Every user-facing Kalshi setting, as the owner's desk shows and edits it.

``view`` lists each setting by its card name with its stored value (never a key: the two key settings show only
the key store's "set" / "not set" / "damaged"), whether it is NULL, how it is edited and what values it takes.
``write`` checks one value and writes it through Hermes's own config writer (what ``hermes config set`` runs);
``None`` puts the setting back to NULL through the unsetter.

Three groups are not written here, and the answer says where they are:
- ``kalshi.live_orders_enabled``: derived from the desk's one mode (Live arms, Paper is the off), never a switch;
  both live caps: the Account widget in Live mode (``seal.arm_from_desk`` / ``disarm_from_desk``);
- the key id and private key: only the Account widget, which makes the key pair on this computer and keeps it in
  the encrypted key store, never config.yaml; a private key is never pasted in;
- ``kalshi.opening_live_armed``: it would arm AUTOMATIC live orders, which the owner has not asked for, so it is
  shown as not available and refused.
``kalshi.live_environment`` is switched through ``seal.set_environment``, only while nothing is armed.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import fees, seal, settings
from .errors import KalshiError
from .settings import (
    API_KEY_ID,
    FEE_RATE,
    LEDGER_PATH,
    LIVE_DAILY_CAP,
    LIVE_ENVIRONMENT,
    LIVE_ORDER_CAP,
    LIVE_ORDERS,
    OPENING_CONTRACTS,
    OPENING_DAILY_CAP,
    OPENING_ENABLED,
    OPENING_LIVE,
    OPENING_MAX_MARKETS,
    OPENING_MAX_PRICE_CENTS,
    OPENING_SERIES,
    OPENING_SIDE,
    OPENING_WITHIN,
    PAPER_CASH,
    PAPER_MAX,
    POLL_SECONDS,
    PRIVATE_KEY,
    opening_side,
    raw,
    setting_name,
)

# The card's SETTINGS order, then the live environment this slice adds.
ORDER = (LIVE_ORDERS, API_KEY_ID, PRIVATE_KEY, PAPER_CASH, PAPER_MAX, FEE_RATE, LEDGER_PATH, POLL_SECONDS,
         OPENING_ENABLED, OPENING_WITHIN, OPENING_SERIES, OPENING_SIDE, OPENING_MAX_PRICE_CENTS, OPENING_CONTRACTS,
         OPENING_MAX_MARKETS, OPENING_DAILY_CAP, LIVE_ORDER_CAP, LIVE_DAILY_CAP, LIVE_ENVIRONMENT, OPENING_LIVE)

MAX_DOLLARS = Decimal(1000000)
MAX_CONTRACTS = 10000
WINDOWS_PER_DAY = 96  # KXBTC15M opens a market every 15 minutes
OPENING_SERIES_V1 = "KXBTC15M"
LEDGER_DIR = "kalshi"  # paper ledgers live under <home>/kalshi/, where the paper setup door puts its own

_KEY_WHERE = ("the Account widget: a key made on this computer, kept in the desk's encrypted key store (never "
              "config.yaml); a private key is never pasted in")
ELSEWHERE = {
    LIVE_ORDERS: ("mode", "the desk's mode, Paper | Live: choosing Live with both caps set turns it on, choosing "
                          "Paper turns it off; it is not a switch of its own"),
    LIVE_ORDER_CAP: ("account_caps", "the caps in the Account widget, saved while the desk is in Live mode"),
    LIVE_DAILY_CAP: ("account_caps", "the caps in the Account widget, saved while the desk is in Live mode"),
    API_KEY_ID: ("account", _KEY_WHERE),
    PRIVATE_KEY: ("account", _KEY_WHERE),
}
NOT_AVAILABLE = ("not available: it would arm automatic live orders, which the owner has not asked for. Only a "
                 "person's click in the desk sends a live order.")

# (kind, details) for every setting written here
KINDS = {
    PAPER_CASH: ("dollars", {"min": "0.01", "max": str(MAX_DOLLARS)}),
    PAPER_MAX: ("whole", {"min": 1, "max": MAX_CONTRACTS}),
    FEE_RATE: ("rate", {"min": "0", "below": "1", "schedule": str(fees.SCHEDULE_TAKER_RATE)}),
    LEDGER_PATH: ("path", {"under": f"<profile home>/{LEDGER_DIR}/", "suffix": ".json"}),
    POLL_SECONDS: ("whole", {"min": 1, "max": 3600, "unit": "seconds"}),
    OPENING_ENABLED: ("on_off", {}),
    OPENING_WITHIN: ("whole", {"min": 1, "max": 300, "unit": "seconds"}),
    OPENING_SERIES: ("choice", {"choices": [OPENING_SERIES_V1]}),
    OPENING_SIDE: ("choice", {"choices": ["yes", "no"]}),
    OPENING_MAX_PRICE_CENTS: ("whole", {"min": 1, "max": 99, "unit": "cents"}),
    OPENING_CONTRACTS: ("whole", {"min": 1, "max": MAX_CONTRACTS}),
    OPENING_MAX_MARKETS: ("whole", {"min": 1, "max": WINDOWS_PER_DAY}),
    OPENING_DAILY_CAP: ("dollars", {"min": "0.01", "max": str(MAX_DOLLARS)}),
    LIVE_ENVIRONMENT: ("choice", {"choices": list(settings.ENVIRONMENTS), "null_means": "production"}),
}
BY_NAME = {setting_name(key): key for key in ORDER}


def _refuse(key, text):
    name = setting_name(key)
    return KalshiError(400, f"{name} {text}", field=name)


def _whole(key, value, low, high):
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise _refuse(key, f"takes a whole number from {low} to {high}")
    return str(value)


def _dollars(key, value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise _refuse(key, "takes a dollar amount as text or a whole number, such as \"25.50\"")
    text = value.strip() if isinstance(value, str) else str(value)
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise _refuse(key, f"is not a dollar amount: {text[:40]!r}") from None
    if not amount.is_finite() or amount <= 0 or amount > MAX_DOLLARS:
        raise _refuse(key, f"takes a dollar amount above $0 and at most ${MAX_DOLLARS:,}")
    if amount != amount.quantize(Decimal("0.01")):
        raise _refuse(key, "takes whole cents (at most two decimals)")
    return f"{amount:.2f}"


def _rate(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise _refuse(FEE_RATE, "takes a rate such as 0.07")
    text = value.strip() if isinstance(value, str) else str(value)
    if fees.rate_or_none(text) is None:
        raise _refuse(FEE_RATE, "takes a rate such as 0.07; to make it NULL, clear it")
    return text


def _ledger(home, value):
    if not isinstance(value, str) or not value.strip():
        raise _refuse(LEDGER_PATH, "takes a file path")
    allowed = (Path(home) / LEDGER_DIR).resolve()
    target = Path(value.strip())
    if not target.is_absolute():
        raise _refuse(LEDGER_PATH, f"takes a full path under {allowed}")
    resolved = target.resolve()
    if resolved.suffix.lower() != ".json" or resolved.parent != allowed:
        # the ledger is rewritten whole on every fill: it must never point at config.yaml, the live journal or the
        # key file, so it stays a .json file directly in this profile's own kalshi folder
        raise _refuse(LEDGER_PATH, f"takes a .json file directly in {allowed}")
    return resolved.as_posix()


def _choice(key, value, choices):
    text = value.strip().lower() if isinstance(value, str) else ""
    for choice in choices:
        if text == choice.lower():
            return choice
    raise _refuse(key, f"is one of {', '.join(choices)}")


def checked_text(key, value, home):
    """The text Hermes's writer gets for one setting, or a 400 naming the setting. Never echoes a long value."""
    kind, details = KINDS[key]
    if key == LEDGER_PATH:
        return _ledger(home, value)
    if key == FEE_RATE:
        return _rate(value)
    if kind == "dollars":
        return _dollars(key, value)
    if kind == "whole":
        return _whole(key, value, details["min"], details["max"])
    if kind == "on_off":
        if not isinstance(value, bool):
            raise _refuse(key, "takes true (on) or false (off)")
        return "true" if value else "false"
    return _choice(key, value, details["choices"])


def _shown(key, value):
    if value is None:
        return None
    if key == OPENING_SIDE:
        return opening_side(value)
    if isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _problem(key, value, home):
    if value is None:
        return None
    if key == OPENING_SIDE:
        value = opening_side(value)
    elif key == OPENING_ENABLED:
        return None if isinstance(value, bool) else f"{setting_name(key)} is set but is not on or off"
    elif isinstance(value, float) and value.is_integer():
        value = int(value)
    try:
        checked_text(key, value if not isinstance(value, float) else str(value), home)
    except KalshiError as exc:
        return f"the stored value is not one this desk would write: {exc}"
    return None


def view(cfg, home, key_presence, writable):
    """One row per setting, in the card's order. ``key_presence`` is the key store's answer for the configured
    environment; the key settings show nothing else."""
    rows = []
    for key in ORDER:
        name = setting_name(key)
        row = {"setting": name, "key": key}
        if key in (API_KEY_ID, PRIVATE_KEY):
            row.update(value=(key_presence or {}).get(key, "not shown here"), null=None, editable=False,
                       edited_in=ELSEWHERE[key][0], where=ELSEWHERE[key][1],
                       config_value_ignored=raw(cfg, key) is not None)
        elif key == OPENING_LIVE:
            row.update(value=None, null=raw(cfg, key) is None, editable=False, available=False,
                       edited_in=None, where=NOT_AVAILABLE)
        elif key in ELSEWHERE:
            value = raw(cfg, key)
            row.update(value=settings.live_orders_on(cfg) if key == LIVE_ORDERS else _shown(key, value),
                       null=value is None, editable=False, edited_in=ELSEWHERE[key][0], where=ELSEWHERE[key][1])
        else:
            value = raw(cfg, key)
            kind, details = KINDS[key]
            row.update(value=_shown(key, value), null=value is None, editable=bool(writable), edited_in="settings",
                       kind=kind, **details, problem=_problem(key, value, home))
        rows.append(row)
    return {"settings": rows, "writable": bool(writable)}


def write(cfg, home, name, value, writer, unsetter):
    """Write one setting by its card name. ``value`` None puts it back to NULL."""
    key = BY_NAME.get(name) if isinstance(name, str) else None
    if key is None:
        raise KalshiError(400, "that is not a Kalshi desk setting", field="setting")
    if key == OPENING_LIVE:
        raise KalshiError(403, f"{name} is {NOT_AVAILABLE}", field=name)
    if key in ELSEWHERE:
        raise KalshiError(409, f"{name} is not set here; it is set from {ELSEWHERE[key][1]}.", field=name)
    if writer is None:
        raise KalshiError(409, "this Hermes cannot write settings from the desk; nothing changed", field=name)
    if key == LIVE_ENVIRONMENT:
        if value is None:
            value = "production"
        return seal.set_environment(home, writer, _choice(key, value, settings.ENVIRONMENTS))
    if value is None:
        if unsetter is None:
            raise KalshiError(409, f"this Hermes cannot put {name} back to NULL from the desk", field=name)
        settings.unset_setting(unsetter, name)
        return {"setting": name, "null": True}
    settings.write_setting(writer, name, checked_text(key, value, home))
    return {"setting": name, "null": False}
