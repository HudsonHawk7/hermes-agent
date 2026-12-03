"""The desk seal: what makes the live switch and caps in config.yaml count.

``kalshi.live_orders_enabled``, ``kalshi.live_order_cap_usd`` and ``kalshi.live_daily_cap_usd`` stay in the
settings store (config.yaml), where the desk's toggle writes them. config.yaml can be written by ``hermes config
set`` and by any agent file tool, so on its own it never arms live orders. A send also needs a seal:

    HMAC-SHA256(secret, {owner home, live_orders_enabled, order cap in cents, daily cap in cents})

``<home>/kalshi_desk/live/seal.json`` holds the sealed values and the MAC. The secret is 32 random bytes in the OS
keychain (``agent.vault_keychain``), in ONE entry per home whose account is derived from the home path, so there is
never an older entry left behind for an older seal to verify against:
- every ``seal_from_desk`` writes a NEW secret into that entry, so a copy of any earlier seal.json stops verifying;
- the desk turning live orders OFF removes seal.json and deletes the entry;
- ``settle`` revokes the seal (file and entry) whenever a read finds config OFF, a cap unset, unreadable or
  different from the seal, or the seal damaged. The connector runs it on every send and the owner's desk
  snapshot on every poll, so a config-only OFF followed by a config-only ON stays OFF once either has read it.

``seal_from_desk`` is the function the owner's desk route calls on a person's click. That route is the next slice;
in this one only tests call it. ``verify`` is the send gate's check: config values without a valid matching seal
mean live orders are OFF, said in words.

NOT covered, stated plainly:
- config turned OFF and back ON with no read in between (no send, no desk snapshot while it was off): the seal
  still matches and verifies;
- code running as the same OS user (an agent's terminal or execute_code) can read the keychain secret, call
  ``seal_from_desk`` itself, or call the desk route with the session token the dashboard serves locally;
- a revoke while the keychain cannot be reached removes seal.json but not the secret; a seal.json copy put back
  before the next desk seal or OFF would verify once the keychain answers again (the refusal says so).
No agent tool imports this module (tests/plugins/kalshi_desk/test_kalshi_tools_boundary.py).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path

from . import settings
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


def _home_key(home):
    return os.path.normcase(str(Path(home).resolve()))


def _ref(home):
    """The one keychain entry for this home's seal. Derived, not random: rotating means overwriting it."""
    digest = hashlib.sha256(_home_key(home).encode("utf-8")).hexdigest()[:32]
    return {"service": SERVICE, "account": f"kalshi-seal-{digest}"}


def _mac(secret, home, enabled, order_cap_cents, daily_cap_cents):
    message = json.dumps({
        "v": 2,
        "home": _home_key(home),
        "live_orders_enabled": enabled,
        "live_order_cap_cents": order_cap_cents,
        "live_daily_cap_cents": daily_cap_cents,
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _cap(value, field):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise KalshiError(400, f"{field} must be a whole number of cents above 0", field=field)
    return value


def _path(home):
    return Path(home) / SUBDIR / FILENAME


def _read_or_none(path):
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _sealed(record):
    return (record.get("live_orders_enabled"), record.get("live_order_cap_cents"), record.get("live_daily_cap_cents"))


def seal_from_desk(home, live_orders_enabled, order_cap_cents, daily_cap_cents):
    """Seal the switch and caps the owner just set in the desk, with the same values the desk writes to config.yaml.
    ON writes a new secret (every earlier seal stops verifying); OFF removes the seal and its secret."""
    home = require_owner_home(home)
    if not isinstance(live_orders_enabled, bool):
        raise KalshiError(400, "live_orders_enabled must be true or false", field="live_orders_enabled")
    order_cap = _cap(order_cap_cents, "live_order_cap_cents")
    daily_cap = _cap(daily_cap_cents, "live_daily_cap_cents")
    if not live_orders_enabled:
        revoke(home)
        return {"live_orders_enabled": False, "sealed": False}
    if order_cap is None or daily_cap is None:
        raise KalshiError(400, "live orders need both caps set; there is no default cap", field="live_order_cap_cents")
    kc = _keychain()
    ref = _ref(home)
    secret = base64.urlsafe_b64encode(os.urandom(32))
    try:
        kc.store_key(ref, secret)  # overwrites the entry: the secret behind every earlier seal is gone
    except kc.KeychainUnavailable as exc:
        raise KalshiError(503, f"the desk could not seal the live settings: {exc}", field="keychain") from None
    record = {"version": 2, "live_orders_enabled": True, "live_order_cap_cents": order_cap,
              "live_daily_cap_cents": daily_cap, "mac": _mac(secret, home, True, order_cap, daily_cap)}
    from hermes_dir_acl import make_user_dir
    from utils import atomic_write_bytes
    path = _path(home)
    try:
        make_user_dir(path.parent, mode=0o700, parents=True, exist_ok=True)
        atomic_write_bytes(path, json.dumps(record, indent=2).encode("utf-8"), mode=0o600, fsync_dir=True)
    except OSError as exc:  # any older seal.json still on disk no longer verifies: the secret was replaced
        kc.delete_key(ref)
        raise KalshiError(500, f"the desk seal could not be written ({type(exc).__name__}); live orders are OFF",
                          field="seal") from None
    return {"live_orders_enabled": True, "sealed": True}


def revoke(home):
    """Remove seal.json and its keychain secret. If a seal was there and the secret cannot be deleted, say so."""
    path = _path(home)
    existed = path.exists()
    path.unlink(missing_ok=True)
    if _keychain().delete_key(_ref(home)) or not existed:
        return
    raise KalshiError(503, f"{_OFF} the desk seal was removed, but its keychain secret could not be deleted (the "
                           "OS keychain did not answer). Turn live orders off from the owner's desk once the "
                           "keychain answers. Nothing was sent.", field="keychain")


def settle(home, cfg):
    """Revoke the seal unless config still says ON with exactly the sealed caps. Called with every config read the
    connector's send makes and every owner's desk snapshot, so a config-only OFF cannot leave an armed seal.
    Returns why it revoked (a refusal to show), or None when there was no seal or it still matches."""
    path = _path(home)
    if not path.exists():
        return None
    try:
        caps = (settings.live_cap_cents(cfg, settings.LIVE_ORDER_CAP),
                settings.live_cap_cents(cfg, settings.LIVE_DAILY_CAP))
    except ValueError:
        caps = None
    record = _read_or_none(path)
    if settings.live_orders_on(cfg) and caps and None not in caps and record and _sealed(record) == (True, *caps):
        return None
    revoke(home)
    sealed = _describe(_sealed(record)) if record else "the seal file was damaged"
    return (f"{_OFF} config.yaml's live switch and caps do not match what the owner's desk sealed ({sealed}), so "
            f"the seal is revoked; setting config back does not re-arm it. {_ONLY_THE_DESK}")


def verify(home, order_cap_cents, daily_cap_cents):
    """Raise unless a valid desk seal says live orders are ON with exactly these caps (config's values)."""
    home = Path(home)
    path = _path(home)
    if not path.exists():
        raise KalshiError(403, f"{_OFF} kalshi.live_orders_enabled is on in config.yaml, but the owner's desk has "
                               f"not sealed it (or the seal was revoked). {_ONLY_THE_DESK}", field="seal")
    record = _read_or_none(path)
    if record is None:
        raise KalshiError(403, f"{_OFF} the desk seal ({path}) is damaged. Turn live orders on again from the "
                               f"owner's desk. {_ONLY_THE_DESK}", field="seal")
    kc = _keychain()
    try:
        secret = kc.load_key(_ref(home))
    except kc.KeychainUnavailable as exc:
        raise KalshiError(403, f"{_OFF} the desk seal cannot be checked ({exc}). Nothing was sent.",
                          field="seal") from None
    if not secret:
        raise KalshiError(403, f"{_OFF} this home's desk seal secret is not in the keychain (revoked, or the seal "
                               f"was made somewhere else). Turn live orders on again from the owner's desk. "
                               f"Nothing was sent.", field="seal")
    sealed = _sealed(record)
    if not hmac.compare_digest(str(record.get("mac") or ""), _mac(secret, home, *sealed)):
        raise KalshiError(403, f"{_OFF} the desk seal does not check out (edited, copied, or replaced by a later "
                               f"seal). {_ONLY_THE_DESK}", field="seal")
    if sealed != (True, order_cap_cents, daily_cap_cents):
        raise KalshiError(403, f"{_OFF} config.yaml's live switch and caps do not match what the owner's desk sealed "
                               f"({_describe(sealed)}). {_ONLY_THE_DESK}", field="seal")


def _describe(sealed):
    enabled, order_cap, daily_cap = sealed
    if enabled is not True or not isinstance(order_cap, int) or not isinstance(daily_cap, int):
        return "the desk sealed live orders off"
    return f"the desk sealed on, ${order_cap / 100:.2f} per order, ${daily_cap / 100:.2f} per day"
