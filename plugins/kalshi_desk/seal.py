"""The desk seal: what makes the live switch and caps in config.yaml count.

``kalshi.live_orders_enabled``, ``kalshi.live_order_cap_usd`` and ``kalshi.live_daily_cap_usd`` stay in the
settings store (config.yaml), where the desk's toggle writes them. config.yaml can be written by ``hermes config
set`` and by any agent file tool, so on its own it never arms live orders. A send also needs a seal:

    HMAC-SHA256(secret, {owner home, live_orders_enabled, order cap in cents, daily cap in cents})

The secret is 32 random bytes in the OS keychain (``agent.vault_keychain``, its own entry, not the key store's).
``<home>/kalshi_desk/live/seal.json`` holds the sealed values, the MAC and a non-secret pointer to the entry.
``seal_from_desk`` writes it, and only the owner's desk route calls that, on a person's click. ``verify`` is the
send gate's check: config values that do not match a valid seal mean live orders are OFF, said in words.

Turning OFF never needs the seal: a switch that is off in config is off. Lowering a cap in config alone also
reads as OFF (it no longer matches); the desk re-seals the new value.

What this does not stop: a process running as the same OS user can read the keychain secret or call
``seal_from_desk`` itself. It stops a config edit or ``hermes config set`` from arming the desk or raising a cap.
No agent tool imports this module (tests/plugins/kalshi_desk/test_kalshi_tools_boundary.py).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from contextlib import suppress
from pathlib import Path

from .errors import KalshiError
from .keystore import SUBDIR
from .owner import require_owner_home

SERVICE = "Hermes Kalshi desk seal"
FILENAME = "seal.json"
_OFF = "Live orders are OFF:"
_ONLY_THE_DESK = ("Only the switch in the owner's desk arms live orders or raises a cap; a config.yaml edit or "
                  "`hermes config set` cannot. Nothing was sent.")


def _keychain():
    from agent import vault_keychain
    return vault_keychain


def _message(home, enabled, order_cap_cents, daily_cap_cents):
    return json.dumps({
        "v": 1,
        "home": os.path.normcase(str(Path(home).resolve())),
        "live_orders_enabled": enabled,
        "live_order_cap_cents": order_cap_cents,
        "live_daily_cap_cents": daily_cap_cents,
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _mac(secret, home, enabled, order_cap_cents, daily_cap_cents):
    return hmac.new(secret, _message(home, enabled, order_cap_cents, daily_cap_cents), hashlib.sha256).hexdigest()


def _cap(value, field):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise KalshiError(400, f"{field} must be a whole number of cents above 0", field=field)
    return value


def _paths(home):
    directory = Path(home) / SUBDIR
    return directory, directory / FILENAME


def seal_from_desk(home, live_orders_enabled, order_cap_cents, daily_cap_cents):
    """Seal the switch and caps the owner just set in the desk. Called only by the owner's desk route, after a
    person's click, with the same values it writes to config.yaml. Arming needs both caps."""
    home = require_owner_home(home)
    if not isinstance(live_orders_enabled, bool):
        raise KalshiError(400, "live_orders_enabled must be true or false", field="live_orders_enabled")
    order_cap = _cap(order_cap_cents, "live_order_cap_cents")
    daily_cap = _cap(daily_cap_cents, "live_daily_cap_cents")
    if live_orders_enabled and (order_cap is None or daily_cap is None):
        raise KalshiError(400, "live orders need both caps set; there is no default cap", field="live_order_cap_cents")
    kc = _keychain()
    directory, path = _paths(home)
    old = _read_or_none(path)
    ref, secret = _reusable_secret(kc, old, directory)
    if secret is None:
        secret = base64.urlsafe_b64encode(os.urandom(32))
        ref = {**kc.new_ref(directory), "service": SERVICE}
        try:
            kc.store_key(ref, secret)
        except kc.KeychainUnavailable as exc:
            raise KalshiError(503, f"the desk could not seal the live settings: {exc}", field="keychain") from None
    record = {
        "version": 1,
        "ref": ref,
        "live_orders_enabled": live_orders_enabled,
        "live_order_cap_cents": order_cap,
        "live_daily_cap_cents": daily_cap,
        "mac": _mac(secret, home, live_orders_enabled, order_cap, daily_cap),
    }
    from hermes_dir_acl import make_user_dir
    from utils import atomic_write_bytes
    try:
        make_user_dir(directory, mode=0o700, parents=True, exist_ok=True)
        atomic_write_bytes(path, json.dumps(record, indent=2).encode("utf-8"), mode=0o600, fsync_dir=True)
    except OSError as exc:
        if old is None or (old.get("ref") or {}).get("account") != ref.get("account"):
            kc.delete_key(ref)
        raise KalshiError(500, f"the desk seal could not be written ({type(exc).__name__}); live orders stay as "
                               "they were", field="seal") from None
    if old is not None and (old.get("ref") or {}).get("account") != ref.get("account"):
        with suppress(Exception):
            if kc.owns(old["ref"], directory):
                kc.delete_key(old["ref"])
    return {"live_orders_enabled": live_orders_enabled, "sealed": True}


def _reusable_secret(kc, old, directory):
    ref = (old or {}).get("ref")
    if not isinstance(ref, dict) or not ref.get("account") or not kc.owns(ref, directory):
        return None, None
    try:
        secret = kc.load_key(ref)
    except kc.KeychainUnavailable as exc:
        raise KalshiError(503, f"the desk could not seal the live settings: {exc}", field="keychain") from None
    return (ref, secret) if secret else (None, None)


def _read_or_none(path):
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def verify(home, order_cap_cents, daily_cap_cents):
    """Raise unless a valid desk seal says live orders are ON with exactly these caps (config's values)."""
    home = Path(home)
    directory, path = _paths(home)
    if not path.exists():
        raise KalshiError(403, f"{_OFF} kalshi.live_orders_enabled is on in config.yaml, but the owner's desk never "
                               f"sealed it. {_ONLY_THE_DESK}", field="seal")
    record = _read_or_none(path)
    if record is None:
        raise KalshiError(403, f"{_OFF} the desk seal ({path}) is damaged. Turn live orders on again from the "
                               f"owner's desk. {_ONLY_THE_DESK}", field="seal")
    kc = _keychain()
    ref = record.get("ref")
    if not isinstance(ref, dict) or not ref.get("account") or not kc.owns(ref, directory):
        raise KalshiError(403, f"{_OFF} the desk seal was made for another folder. {_ONLY_THE_DESK}", field="seal")
    try:
        secret = kc.load_key(ref)
    except kc.KeychainUnavailable as exc:
        raise KalshiError(403, f"{_OFF} the desk seal cannot be checked ({exc}). Nothing was sent.",
                          field="seal") from None
    if not secret:
        raise KalshiError(403, f"{_OFF} the desk seal's keychain entry is gone. Turn live orders on again from the "
                               f"owner's desk. Nothing was sent.", field="seal")
    sealed = (record.get("live_orders_enabled"), record.get("live_order_cap_cents"), record.get("live_daily_cap_cents"))
    if not hmac.compare_digest(str(record.get("mac") or ""), _mac(secret, home, *sealed)):
        raise KalshiError(403, f"{_OFF} the desk seal does not check out (edited or copied). {_ONLY_THE_DESK}",
                          field="seal")
    if sealed != (True, order_cap_cents, daily_cap_cents):
        raise KalshiError(403, f"{_OFF} config.yaml's live switch and caps do not match what the owner's desk sealed "
                               f"({_describe(sealed)}). {_ONLY_THE_DESK}", field="seal")


def _describe(sealed):
    enabled, order_cap, daily_cap = sealed
    if enabled is not True:
        return "the desk sealed live orders off"
    return f"the desk sealed on, ${order_cap / 100:.2f} per order, ${daily_cap / 100:.2f} per day"
