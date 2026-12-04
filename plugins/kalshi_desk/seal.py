"""The desk seal: what makes the live switch and caps in config.yaml count.

``kalshi.live_orders_enabled``, ``kalshi.live_order_cap_usd`` and ``kalshi.live_daily_cap_usd`` stay in the
settings store (config.yaml). The desk has ONE visible control for them, its mode: choosing Live (with both caps
set) is the arm, choosing Paper is the off; ``kalshi.mode`` and ``kalshi.live_orders_enabled`` are written together
here and nowhere else. config.yaml can be written by ``hermes config set`` and by any agent file tool, so on its own
it never arms live orders. A send also needs ``kalshi.mode`` live and a seal:

    HMAC-SHA256(secret, {owner home, Kalshi environment, live_orders_enabled, order cap in cents, daily cap in cents})

``<home>/kalshi_desk/live/seal.json`` (``kalshi_desk/demo/`` for Kalshi's demo) holds the sealed values and the MAC.
The secret is 32 random bytes in the OS keychain (``agent.vault_keychain``), in ONE entry per home and environment
whose account is derived from both, so there is never an older entry left behind for an older seal to verify
against, and a demo seal never verifies for production. A seal counts only while ``kalshi.live_environment``
names its environment:
- every ``seal_from_desk`` writes a NEW secret into that entry, so a copy of any earlier seal.json stops verifying;
- the desk turning live orders OFF removes seal.json and deletes the entry;
- ``settle`` revokes the seal (file and entry) whenever a read finds config OFF or not in Live mode, a cap unset,
  unreadable or
  different from the seal, or the seal damaged. The connector runs it on every send and the owner's desk
  snapshot on every poll, so a config-only OFF followed by a config-only ON stays OFF once either has read it.

``arm_from_desk`` and ``disarm_from_desk`` are what the owner's desk routes call on a person's click: arm writes
config first, seals second and records the caps it armed with third (``armed_caps.json``, kept through Paper: the
one-click Live re-arms only with exactly those caps, so caps raised in config.yaml never arm by a Live click); off revokes every environment's seal and secret itself (no later read needed) and
writes config off. Every seal operation (arm, off, seal, revoke, settle, verify) runs under one lock across threads and
processes, and ``settle`` reads config inside it, so a poll can never undo a click in progress. ``verify`` is the
send gate's check: config values without a valid matching seal mean live orders are OFF, said in words.

NOT covered, stated plainly:
- config turned OFF and back ON by hand (``hermes config set``, a file edit), not by the desk, with no send and
  no desk snapshot in between: the seal still matches and verifies (the desk's own OFF does revoke);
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
import threading
from pathlib import Path

from . import settings
from .errors import KalshiError
from .filelock import exclusive
from .keystore import SET, SUBDIR, KeyStore, subdir
from .owner import require_owner_home

SERVICE = "Hermes Kalshi desk seal"
FILENAME = "seal.json"
# The caps this desk last armed with, per environment. It survives Paper, so the one-click Live can re-arm only with
# caps the owner himself saved in the desk; MAC'd under its own keychain secret like the seal, so an edit, a copy or
# a missing secret reads as no record at all.
CAPS_SERVICE = "Hermes Kalshi desk armed caps"
CAPS_FILENAME = "armed_caps.json"
CAPS_OUTSIDE = "The caps changed outside the desk. Save them in Account to arm."
_THREAD_LOCK = threading.Lock()
_BUSY = ("the desk seal is busy (another arm, off or check did not finish in time). Nothing changed; try again in "
         "a moment.")
_OFF = "Live orders are OFF:"
_ONLY_THE_DESK = ("Only the switch in the owner's desk arms live orders or raises a cap; a config.yaml edit or "
                  "`hermes config set` cannot. Nothing was sent.")


def _keychain():
    from agent import vault_keychain
    return vault_keychain


def _home_key(home):
    return os.path.normcase(str(Path(home).resolve()))


def _ref(home, environment):
    """The one keychain entry for this home's seal in one Kalshi environment. Derived, not random: rotating means
    overwriting it. Production and demo never share a secret, so a demo seal never verifies for production."""
    digest = hashlib.sha256(f"{_home_key(home)}\n{environment}".encode()).hexdigest()[:32]
    return {"service": SERVICE, "account": f"kalshi-seal-{digest}"}


def _mac(secret, home, environment, enabled, order_cap_cents, daily_cap_cents):
    message = json.dumps({
        "v": 3,
        "home": _home_key(home),
        "environment": environment,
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


def _path(home, environment):
    return Path(home) / subdir(environment) / FILENAME


def _lock(home):
    """One seal operation at a time, across threads and processes and both environments: arm (config write +
    seal), off (revoke + config write), settle (config read + revoke) and verify never interleave, so a poll
    cannot undo a click."""
    return exclusive(Path(home) / SUBDIR / ".seal.lock", _THREAD_LOCK, _BUSY, "seal")


def _dollars(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def arm_from_desk(home, writer, order_cap_cents, daily_cap_cents, environment="production", read_config=None,
                  live_click=False):
    """The owner's desk turns live orders ON for one Kalshi environment: config first (both caps, the mode, then
    the switch), then the seal, as one locked step. Needs that environment's connected key and both caps; there is
    no default cap. ``environment`` is the one the person's click named; with ``read_config`` the arm is refused,
    before the lock and again inside it, when config names another, and (unless this is the click choosing Live,
    ``live_click``) when the desk is not in Live mode: caps are set only in Live. The Live click (``live_click``)
    arms only with the caps this desk last armed in this environment (``remembered_caps``); every arm records its
    caps as that. A failed config write leaves it OFF; a failed seal or record write sets the switch in config back
    off and says so."""
    home = require_owner_home(home)
    subdir(environment)
    order_cap = _cap(order_cap_cents, "live_order_cap_cents")
    daily_cap = _cap(daily_cap_cents, "live_daily_cap_cents")
    if order_cap is None or daily_cap is None:
        raise KalshiError(400, "live orders need both caps set; there is no default cap", field="live_order_cap_cents")
    if writer is None:
        raise KalshiError(409, "this Hermes cannot write settings from the desk; live orders stay OFF",
                          field=settings.setting_name(settings.LIVE_ORDERS))
    _require_connected(home, environment)
    if read_config is not None:  # refused before the lock too, so a refused click leaves no file behind
        _require_configured(read_config(), environment, not live_click)
    with _lock(home):
        _require_connected(home, environment)  # a key change takes this lock too: it cannot slip in between
        if read_config is not None:
            _require_configured(read_config(), environment, not live_click)
        if live_click and _remembered(home, environment) != (order_cap, daily_cap):
            raise KalshiError(409, f"{CAPS_OUTSIDE} Live orders stay OFF; nothing changed.", field="armed_caps")
        try:
            for key, text in ((settings.LIVE_ORDER_CAP, _dollars(order_cap)),
                              (settings.LIVE_DAILY_CAP, _dollars(daily_cap)), (settings.MODE, "live"),
                              (settings.LIVE_ORDERS, "true")):
                settings.write_setting(writer, settings.setting_name(key), text)
        except KalshiError as exc:
            note = _revoke_note(home, environment)
            raise KalshiError(exc.status, f"{exc}. Live orders are OFF{note}.", field=exc.field) from None
        try:
            _seal(home, environment, order_cap, daily_cap)
        except Exception as exc:  # a raw keychain fault too: config must not stay ON with no seal behind it
            named = _named(exc)
            raise KalshiError(named.status, f"{named}{_switch_back_off(writer)}", field=named.field) from None
        try:
            _remember_caps(home, environment, order_cap, daily_cap)
        except Exception as exc:  # an arm whose caps are not on record is not left armed
            named = _named(exc)
            note = _revoke_note(home, environment)
            raise KalshiError(named.status, f"{named}{_switch_back_off(writer)}{note}", field=named.field) from None
    return {"armed": True, "live_orders_enabled": True, "environment": environment, "order_cap_cents": order_cap,
            "daily_cap_cents": daily_cap}


def _require_connected(home, environment):
    presence = KeyStore(home, environment).presence()
    if presence["private_key"] != SET or presence["api_key_id"] != SET:
        raise KalshiError(409, f"Connect your Kalshi {environment} account first (the desk's key is "
                               f"{presence['private_key']}, its Key ID {presence['api_key_id']}); live orders stay "
                               "OFF", field="api_key_id")


def change_key(home, environment, action, check=None):
    """A key change (a new pair, a new Key ID, Disconnect) as one locked step: ``check()`` first (a refused change
    leaves the seal alone), then this environment's seal is revoked, then ``action()``. A seal made while one key
    was connected never stays armed for another. Returns ``action()``."""
    home = require_owner_home(home)
    subdir(environment)
    with _lock(home):
        if check is not None:
            check()
        _revoke(home, environment)
        return action()


def under_lock(home, action):
    """``action()`` under the seal lock, so it never interleaves with an arm or a key change."""
    with _lock(require_owner_home(home)):
        return action()


def _require_configured(cfg, environment, need_live):
    name = settings.setting_name(settings.LIVE_ENVIRONMENT)
    try:
        configured = settings.live_environment(cfg)
    except ValueError as exc:
        raise KalshiError(400, f"{exc}. Live orders stay OFF; nothing changed.", field=name) from None
    if configured != environment:
        raise KalshiError(409, f"the desk asked for Kalshi {environment}, but {name} now says {configured} (it "
                               "changed after the desk drew it). Live orders stay OFF; nothing changed.", field=name)
    if need_live and not settings.mode_is_live(cfg):
        mode = settings.setting_name(settings.MODE)
        raise KalshiError(409, f"the desk is in Paper mode ({mode}); choose Live first. Paper sends nothing; "
                               "nothing changed.", field=mode)


def _switch_back_off(writer):
    """After the seal failed: config's switch goes back off, so config never says ON for a desk that is not."""
    name = settings.setting_name(settings.LIVE_ORDERS)
    try:
        settings.write_setting(writer, name, "false")
    except KalshiError as exc:
        return f"; {name} could not be set back off ({exc}), but without a seal live orders are OFF"
    return f"; {name} was set back off"


def _named(exc):
    """A failure as a refusal the desk can show: its own words for a desk refusal, only its kind for anything else."""
    if isinstance(exc, KalshiError):
        return exc
    return KalshiError(500, f"the desk hit {type(exc).__name__}", field="seal")


def disarm_from_desk(home, writer):
    """The owner's desk choosing Paper: live orders OFF in every environment. Each seal and its secret go first,
    then config says off and paper. All are tried even if one fails, so a config-only ON afterwards stays OFF without
    any read."""
    home = require_owner_home(home)
    failures = []
    with _lock(home):
        for environment in settings.ENVIRONMENTS:
            try:
                _revoke(home, environment)
            except Exception as exc:  # any fault: the other environments and the config write still run
                failures.append(_named(exc))
        try:
            if writer is None:
                raise KalshiError(409, "this Hermes cannot write settings from the desk",
                                  field=settings.setting_name(settings.LIVE_ORDERS))
            settings.write_setting(writer, settings.setting_name(settings.LIVE_ORDERS), "false")
        except Exception as exc:
            failures.append(_named(exc))
        if writer is not None:
            try:
                settings.write_setting(writer, settings.setting_name(settings.MODE), "paper")
            except Exception as exc:
                failures.append(_named(exc))
    if failures:
        first = failures[0]
        raise KalshiError(first.status, f"{'; '.join(str(f) for f in failures)}. The seal is gone, so live orders "
                                        "are OFF.", field=first.field)
    return {"armed": False, "live_orders_enabled": False}


def set_environment(home, writer, environment):
    """The owner's desk switches ``kalshi.live_environment``, only while no environment is sealed: a switch never
    moves an armed desk from demo money to real money or back. Same lock as arm and off."""
    home = require_owner_home(home)
    subdir(environment)
    name = settings.setting_name(settings.LIVE_ENVIRONMENT)
    if writer is None:
        raise KalshiError(409, "this Hermes cannot write settings from the desk", field=name)
    with _lock(home):
        armed = armed_environments(home)
        if armed:
            raise KalshiError(409, f"live orders are armed for Kalshi {', '.join(armed)}; turn them off from the "
                                   f"desk before switching {name}. Nothing changed.", field=name)
        settings.write_setting(writer, name, environment)
    return {"setting": name, "environment": environment}


def armed_environments(home):
    """The environments that have a seal file now (verified or not). Read only."""
    return [env for env in settings.ENVIRONMENTS if _path(home, env).exists()]


def _revoke_note(home, environment):
    """Revoke any earlier seal; say so in the caller's refusal if its secret could not be deleted."""
    try:
        _revoke(home, environment)
    except KalshiError as exc:
        return f" (and: {exc})"
    return ""


def _read_or_none(path):
    """The seal record; None when it is missing or damaged. A read the OS refused right now (locked by a scanner,
    a share that dropped) is not damage: that is a 503 saying the seal could not be checked, and nothing is
    revoked on a guess."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise KalshiError(503, f"{_OFF} the desk seal could not be read just now ({type(exc).__name__}); nothing "
                               "was revoked and nothing was sent. Try again in a moment.", field="seal") from None
    try:
        record = json.loads(text)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def _sealed(record):
    return (record.get("live_orders_enabled"), record.get("live_order_cap_cents"), record.get("live_daily_cap_cents"))


def seal_from_desk(home, live_orders_enabled, order_cap_cents, daily_cap_cents, environment="production"):
    """Seal the switch and caps the owner just set in the desk, with the same values the desk writes to config.yaml.
    ON writes a new secret (every earlier seal stops verifying); OFF removes the seal and its secret."""
    home = require_owner_home(home)
    subdir(environment)
    if not isinstance(live_orders_enabled, bool):
        raise KalshiError(400, "live_orders_enabled must be true or false", field="live_orders_enabled")
    order_cap = _cap(order_cap_cents, "live_order_cap_cents")
    daily_cap = _cap(daily_cap_cents, "live_daily_cap_cents")
    if live_orders_enabled and (order_cap is None or daily_cap is None):
        raise KalshiError(400, "live orders need both caps set; there is no default cap", field="live_order_cap_cents")
    with _lock(home):
        if not live_orders_enabled:
            _revoke(home, environment)
            return {"live_orders_enabled": False, "sealed": False}
        return _seal(home, environment, order_cap, daily_cap)


def _seal(home, environment, order_cap, daily_cap):
    """Write a new secret, then an ON seal.json for these caps. The caller holds the seal lock."""
    kc = _keychain()
    ref = _ref(home, environment)
    secret = base64.urlsafe_b64encode(os.urandom(32))
    try:
        kc.store_key(ref, secret)  # overwrites the entry: the secret behind every earlier seal is gone
    except kc.KeychainUnavailable as exc:
        raise KalshiError(503, f"the desk could not seal the live settings: {exc}", field="keychain") from None
    record = {"version": 3, "environment": environment, "live_orders_enabled": True,
              "live_order_cap_cents": order_cap, "live_daily_cap_cents": daily_cap,
              "mac": _mac(secret, home, environment, True, order_cap, daily_cap)}
    from hermes_dir_acl import make_user_dir
    from utils import atomic_write_bytes
    path = _path(home, environment)
    try:
        make_user_dir(path.parent, mode=0o700, parents=True, exist_ok=True)
        atomic_write_bytes(path, json.dumps(record, indent=2).encode("utf-8"), mode=0o600, fsync_dir=True)
    except OSError as exc:  # any older seal.json still on disk no longer verifies: the secret was replaced
        kc.delete_key(ref)
        raise KalshiError(500, f"the desk seal could not be written ({type(exc).__name__}); live orders are OFF",
                          field="seal") from None
    return {"live_orders_enabled": True, "sealed": True}


def _caps_ref(home, environment):
    digest = hashlib.sha256(f"{_home_key(home)}\n{environment}\narmed caps".encode()).hexdigest()[:32]
    return {"service": CAPS_SERVICE, "account": f"kalshi-armed-caps-{digest}"}


def _caps_path(home, environment):
    return Path(home) / subdir(environment) / CAPS_FILENAME


def _caps_mac(secret, home, environment, order_cap_cents, daily_cap_cents):
    message = json.dumps({
        "v": 1,
        "kind": "armed caps",
        "home": _home_key(home),
        "environment": environment,
        "live_order_cap_cents": order_cap_cents,
        "live_daily_cap_cents": daily_cap_cents,
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _remember_caps(home, environment, order_cap, daily_cap):
    """Record the caps an arm just sealed, under a new secret (an earlier record or a copy of it stops verifying).
    The caller holds the seal lock."""
    kc = _keychain()
    ref = _caps_ref(home, environment)
    secret = base64.urlsafe_b64encode(os.urandom(32))
    try:
        kc.store_key(ref, secret)
    except kc.KeychainUnavailable as exc:
        raise KalshiError(503, f"the desk could not keep the caps it armed with: {exc}", field="keychain") from None
    record = {"version": 1, "environment": environment, "live_order_cap_cents": order_cap,
              "live_daily_cap_cents": daily_cap, "mac": _caps_mac(secret, home, environment, order_cap, daily_cap)}
    from hermes_dir_acl import make_user_dir
    from utils import atomic_write_bytes
    path = _caps_path(home, environment)
    try:
        make_user_dir(path.parent, mode=0o700, parents=True, exist_ok=True)
        atomic_write_bytes(path, json.dumps(record, indent=2).encode("utf-8"), mode=0o600, fsync_dir=True)
    except OSError as exc:
        kc.delete_key(ref)
        raise KalshiError(500, f"the caps the desk armed with could not be written ({type(exc).__name__})",
                          field="armed_caps") from None


def remembered_caps(home, environment="production"):
    """``(order cap, daily cap)`` in cents that this desk last armed with in this environment, or None when there is
    no record or it does not verify (edited, copied, damaged, or its secret is gone or unreachable). Read only; on a
    home that never armed it touches nothing, not even the lock file."""
    home = require_owner_home(home)
    if not _caps_path(home, environment).exists():
        return None
    with _lock(home):
        return _remembered(home, environment)


def _remembered(home, environment):
    try:
        record = json.loads(_caps_path(home, environment).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("environment") != environment:
        return None
    caps = (record.get("live_order_cap_cents"), record.get("live_daily_cap_cents"))
    if any(isinstance(cap, bool) or not isinstance(cap, int) or cap <= 0 for cap in caps):
        return None
    kc = _keychain()
    try:
        secret = kc.load_key(_caps_ref(home, environment))
    except kc.KeychainUnavailable:
        return None
    if not secret or not hmac.compare_digest(str(record.get("mac") or ""),
                                             _caps_mac(secret, home, environment, *caps)):
        return None
    return caps


def revoke(home, environment="production"):
    """Remove seal.json and its keychain secret. If a seal was there and the secret cannot be deleted, say so."""
    with _lock(home):
        _revoke(home, environment)


def _revoke(home, environment):
    """Delete the secret and the file. Deleting the secret alone already makes the seal unverifiable, so a file the
    OS will not remove right now is only reported when the secret could not be deleted either."""
    path = _path(home, environment)
    existed = path.exists()
    unlinked = None
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        unlinked = exc
    if _keychain().delete_key(_ref(home, environment)) or not existed:
        return
    removed = ("the desk seal was removed" if unlinked is None
               else f"the desk seal file could not be removed ({type(unlinked).__name__})")
    raise KalshiError(503, f"{_OFF} {removed}, but its keychain secret could not be deleted (the OS keychain did "
                           "not answer). Turn live orders off from the owner's desk once the keychain answers. "
                           "Nothing was sent.", field="keychain")


def settle(home, read_config, environment="production"):
    """Read config and revoke the seal unless config still says ON, for this environment, with exactly the sealed
    caps, as one locked step: a read taken before an arm can never revoke the seal that arm made. Called by every
    send and every owner's desk snapshot. Returns ``(cfg, reason)``: the config it read, and why it refused (a
    revoke, or a seal that could not be read just now) or None when there was no seal or it still matches."""
    if not _path(home, environment).parent.exists():  # nothing was ever sealed here: no lock file on a fresh home
        return read_config(), None
    with _lock(home):
        cfg = read_config()
        try:
            return cfg, _settle(home, environment, cfg)
        except KalshiError as exc:
            if exc.field != "seal":
                raise
            return cfg, str(exc)


def _settle(home, environment, cfg):
    path = _path(home, environment)
    if not path.exists():
        return None
    try:
        caps = (settings.live_cap_cents(cfg, settings.LIVE_ORDER_CAP),
                settings.live_cap_cents(cfg, settings.LIVE_DAILY_CAP))
    except ValueError:
        caps = None
    try:
        same_environment = settings.live_environment(cfg) == environment
    except ValueError:
        same_environment = False
    record = _read_or_none(path)
    if (same_environment and settings.live_orders_on(cfg) and settings.mode_is_live(cfg) and caps
            and None not in caps and record and _sealed(record) == (True, *caps)):
        return None
    _revoke(home, environment)
    sealed = _describe(_sealed(record)) if record else "the seal file was damaged"
    return (f"{_OFF} config.yaml's mode, live switch, caps and Kalshi environment do not match what the owner's desk "
            f"sealed ({sealed}, {environment}), so the seal is revoked; setting config back does not re-arm it. "
            f"{_ONLY_THE_DESK}")


def verify(home, order_cap_cents, daily_cap_cents, environment="production"):
    """Raise unless a valid desk seal says live orders are ON with exactly these caps (config's values)."""
    home = Path(home)
    with _lock(home):
        _verify(home, environment, order_cap_cents, daily_cap_cents)


def _verify(home, environment, order_cap_cents, daily_cap_cents):
    path = _path(home, environment)
    if not path.exists():
        raise KalshiError(403, f"{_OFF} kalshi.live_orders_enabled is on in config.yaml, but the owner's desk has "
                               f"not sealed it (or the seal was revoked). {_ONLY_THE_DESK}", field="seal")
    record = _read_or_none(path)
    if record is None:
        raise KalshiError(403, f"{_OFF} the desk seal ({path}) is damaged. Turn live orders on again from the "
                               f"owner's desk. {_ONLY_THE_DESK}", field="seal")
    kc = _keychain()
    try:
        secret = kc.load_key(_ref(home, environment))
    except kc.KeychainUnavailable as exc:
        raise KalshiError(403, f"{_OFF} the desk seal cannot be checked ({exc}). Nothing was sent.",
                          field="seal") from None
    if not secret:
        raise KalshiError(403, f"{_OFF} this home's desk seal secret is not in the keychain (revoked, or the seal "
                               f"was made somewhere else). Turn live orders on again from the owner's desk. "
                               f"Nothing was sent.", field="seal")
    sealed = _sealed(record)
    if not hmac.compare_digest(str(record.get("mac") or ""), _mac(secret, home, environment, *sealed)):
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
