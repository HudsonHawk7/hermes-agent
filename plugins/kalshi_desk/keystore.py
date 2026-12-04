"""The Kalshi API key, made on this computer and encrypted at rest under the owner's default home.

The desk makes the key pair itself (``generate``: Ed25519, which Kalshi recommends) and shows only the public half,
which the owner registers on Kalshi (Profile Settings, API Keys, "Create New API Key" with their own public key).
Kalshi then shows a Key ID; ``set_key_id`` stores it. The private key never leaves this file: it is never pasted
in, never shown, never returned, never logged and never put in an error. There is no other key source: not
config.yaml (``kalshi.private_key``) and not a profile secret (``KALSHI_PRIVATE_KEY``).

``<home>/kalshi_desk/live/credentials.json`` (``kalshi_desk/demo/`` for Kalshi's demo environment, a separate key
that never mixes with the production one) holds a Fernet ciphertext of the private key, the Key ID and what the
last test learned, plus a non-secret pointer to an OS keychain entry (``agent.vault_keychain``) holding the Fernet
key. The public key and its fingerprint are derived from the decrypted private key on every read, never stored
beside it: a public key someone swapped into a plain file would otherwise be what the owner registers.

Why not ``agent.vault_store.VaultStore``: its items are browser-autofill kinds (login/payment/address), the
model sees their handles and metadata, and the browser fill path can type a login's password into a page.
A trading key must not be reachable that way, so only the keychain half is shared.

No keychain reachable (no ``keyring`` package, headless box) means no key: the key is never written in plain
text and never written beside its own decryption key.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from .errors import KalshiError
from .owner import require_owner_home

SERVICE = "Hermes Kalshi desk key"
SUBDIR = Path("kalshi_desk", "live")
# Each Kalshi environment keeps its own folder: key, keychain pointer, seal, journal and confirms. A demo key is
# never read by the production connector (its keychain pointer is bound to the demo folder) and the reverse.
SUBDIRS = {"production": SUBDIR, "demo": Path("kalshi_desk", "demo")}
FILENAME = "credentials.json"
SET, NOT_SET, DAMAGED = "set", "not set", "damaged"
ORIGIN = "made_on_this_computer"
RECORD_VERSION = 2
_KEY_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_TRADE_SCOPES = frozenset({"write", "write::trade"})

PASTED = ("The saved Kalshi key was pasted in by an earlier build. This desk uses only a key it made itself: "
          "Disconnect it, then create a new one here.")
NO_KEY_ID = "Paste the Key ID Kalshi shows you first."
CAN_TRADE = "Can read and trade."
READ_ONLY = "Can read your account. Cannot place orders."
SCOPES_UNKNOWN = "Kalshi did not say what this key may do."


class Credentials:
    """The loaded key id and private key object. Prints as a placeholder, never as its contents."""

    __slots__ = ("api_key_id", "key")

    def __init__(self, api_key_id, key):
        self.api_key_id = api_key_id
        self.key = key

    def __repr__(self):
        return "<Kalshi credentials (hidden)>"

    __str__ = __repr__


def _keychain():
    from agent import vault_keychain
    return vault_keychain


def _now_text():
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _check_key_id(api_key_id):
    text = api_key_id.strip() if isinstance(api_key_id, str) else ""
    if not _KEY_ID.fullmatch(text):
        raise KalshiError(400, "That is not a Kalshi Key ID (letters, digits, - and _ only). Copy it from Kalshi's "
                               "API keys page.", field="api_key_id")
    return text


def can_trade(scopes):
    """True when Kalshi's scopes for the key include placing orders, False when they do not, None when unknown."""
    if not isinstance(scopes, list):
        return None
    return any(isinstance(scope, str) and scope in _TRADE_SCOPES for scope in scopes)


def scopes_text(scopes):
    allowed = can_trade(scopes)
    return SCOPES_UNKNOWN if allowed is None else (CAN_TRADE if allowed else READ_ONLY)


def public_view(private_key):
    """The public half of a private key, as Kalshi takes it (PEM ``BEGIN PUBLIC KEY``), with its SHA-256
    fingerprint and kind. Derived, so it always matches the key that signs."""
    from cryptography.hazmat.primitives import serialization

    from . import signing
    public = private_key.public_key()
    pem = public.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    der = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    digest = base64.b64encode(hashlib.sha256(der).digest()).decode("ascii").rstrip("=")
    return {"public_key_pem": pem.decode("ascii"), "fingerprint": f"SHA256:{digest}",
            "key_type": signing.key_type(private_key)}


def _identity(payload):
    from . import signing
    return payload.get("api_key_id"), public_view(signing.load_private_key(payload["private_key"]))["fingerprint"]


def subdir(environment):
    """The folder (under the owner's home) for one Kalshi environment. An unknown name is refused, never mapped."""
    if not isinstance(environment, str) or environment not in SUBDIRS:
        raise KalshiError(400, f"the Kalshi environment is one of {', '.join(SUBDIRS)}", field="environment")
    return SUBDIRS[environment]


class KeyStore:
    def __init__(self, home, environment="production"):
        self._home = require_owner_home(home)
        self._environment = environment
        self._dir = self._home / subdir(environment)
        self._path = self._dir / FILENAME

    def __repr__(self):
        return "<Kalshi key store>"

    # ------------------------------------------------------------------ what the desk may show

    def presence(self):
        """"set", "not set", or "damaged" for the private key and the Key ID: never either value. A key this desk
        did not make (pasted by an earlier build) counts as damaged: it is never used."""
        try:
            payload = self._payload()
        except KalshiError:
            return {"api_key_id": DAMAGED, "private_key": DAMAGED}
        if payload is None:
            return {"api_key_id": NOT_SET, "private_key": NOT_SET}
        return {"api_key_id": SET if payload.get("api_key_id") else NOT_SET, "private_key": SET}

    def connected(self):
        """True when the desk's own private key and the Key ID Kalshi gave for it are both saved."""
        found = self.presence()
        return found["private_key"] == SET and found["api_key_id"] == SET

    def can_trade(self):
        """What the last test learned of the key's scopes: True, False (read only), or None (not known)."""
        try:
            payload = self._payload()
        except KalshiError:
            return None
        return can_trade(payload.get("scopes")) if payload else None

    def account(self):
        """The Account widget's view of this environment's key: no secret, and no Key ID either (only whether one
        is saved). ``state`` is "none", "key_made" (registered with Kalshi next), "connected", or "damaged"."""
        view = {"environment": self._environment, "state": "none", "problem": None, "public_key_pem": None,
                "fingerprint": None, "key_type": None, "created_ts": None, "api_key_id_saved": False,
                "scopes": None, "can_trade": None, "scopes_text": None, "tested_ts": None, "test_ok": None,
                "test_message": None}
        try:
            payload = self._payload()
            if payload is None:
                return view
            from . import signing
            key = signing.load_private_key(payload["private_key"])
        except KalshiError as exc:
            return {**view, "state": "damaged", "problem": str(exc)}
        saved = bool(payload.get("api_key_id"))
        scopes = payload.get("scopes") if isinstance(payload.get("scopes"), list) else None
        return {**view, **public_view(key), "state": "connected" if saved else "key_made",
                "created_ts": payload.get("created_ts"), "api_key_id_saved": saved, "scopes": scopes,
                "can_trade": can_trade(scopes), "scopes_text": scopes_text(scopes) if saved else None,
                "tested_ts": payload.get("tested_ts"), "test_ok": payload.get("test_ok"),
                "test_message": payload.get("test_message")}

    # ------------------------------------------------------------------ the owner's clicks

    def generate(self, replace=False):
        """Make a new Ed25519 key pair here and keep the private half encrypted. Returns ONLY the public key, its
        fingerprint, its kind and when it was made. A key already saved is replaced only with ``replace``."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519
        self.check_generate(replace)
        key = ed25519.Ed25519PrivateKey.generate()
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode("ascii")
        created = _now_text()
        self._write_payload({"origin": ORIGIN, "private_key": pem, "api_key_id": None, "created_ts": created,
                             "scopes": None, "tested_ts": None, "test_ok": None, "test_message": None},
                            replacing=True)
        return {**public_view(key), "created_ts": created}

    def check_generate(self, replace):
        """Refuses a new pair over a saved key unless ``replace`` is True. Changes nothing."""
        if self._path.exists() and replace is not True:
            raise KalshiError(409, f"A Kalshi {self._environment} key is already saved on this desk. Creating a new "
                                   "one disconnects this one until the new public key is registered on Kalshi; "
                                   "confirm to replace it.", field="replace")

    def check_key_id(self, api_key_id):
        """Refuses a Key ID that is not one, or one with no key made here to go with. Changes nothing."""
        key_id = _check_key_id(api_key_id)
        payload = self._payload()
        if payload is None:
            raise KalshiError(409, "Create a key on this computer first (step 1).", field="api_key_id")
        return key_id, payload

    def set_key_id(self, api_key_id):
        """Store the Key ID Kalshi showed for the registered public key. A new Key ID is untested."""
        key_id, payload = self.check_key_id(api_key_id)
        self._write_payload({**payload, "api_key_id": key_id, "scopes": None, "tested_ts": None, "test_ok": None,
                             "test_message": None})
        return self.presence()

    def identity(self):
        """The saved Key ID and the public key's fingerprint, or None: what a test is about. Internal to the desk;
        never put in an answer."""
        payload = self._payload()
        return _identity(payload) if payload and payload.get("api_key_id") else None

    def record_test(self, ok, message, scopes, tested):
        """What the last test said, kept with the key (encrypted): when, whether it worked, and the key's scopes.
        Kept only if the key and Key ID are still the ones tested (``identity()`` before the test): a new key or
        Key ID made while the test ran stays untested. Returns whether it was kept."""
        payload = self._payload()
        if payload is None or tested is None or not payload.get("api_key_id") or _identity(payload) != tested:
            return False
        kept = [scope for scope in scopes if isinstance(scope, str)][:32] if isinstance(scopes, list) else None
        self._write_payload({**payload, "tested_ts": _now_text(), "test_ok": bool(ok),
                             "test_message": str(message)[:300], "scopes": kept})
        return True

    def clear(self):
        record = self._read_record_or_none()
        self._path.unlink(missing_ok=True)
        if record is not None:
            self._release(record.get("ref"))
        return self.presence()

    def credentials(self):
        """For the connector's signing only. Never put the result in an answer, a log, or the environment."""
        payload = self._payload()
        if payload is None:
            raise KalshiError(409, "Connect your Kalshi account first: no key is saved on this desk.",
                              field="api_key_id")
        if not payload.get("api_key_id"):
            raise KalshiError(409, NO_KEY_ID, field="api_key_id")
        from . import signing
        return Credentials(payload["api_key_id"], signing.load_private_key(payload["private_key"]))

    # ------------------------------------------------------------------ the file

    def _payload(self):
        """The decrypted payload, None when no key is saved; a named refusal when it cannot be used."""
        record = self._read_record()
        if record is None:
            return None
        payload = self._decrypt(record)
        if payload.get("origin") != ORIGIN:
            raise KalshiError(409, PASTED, field="keystore")
        return payload

    def _write_payload(self, payload, replacing=False):
        """Encrypt under a fresh Fernet key, write atomically, read it back, then release the old keychain entry."""
        from cryptography.fernet import Fernet
        kc = _keychain()
        fernet_key = Fernet.generate_key()
        ciphertext = Fernet(fernet_key).encrypt(json.dumps(payload).encode("utf-8"))
        ref = {**kc.new_ref(self._dir), "service": SERVICE}
        try:
            kc.store_key(ref, fernet_key)
        except kc.KeychainUnavailable as exc:
            raise KalshiError(503, f"The Kalshi key was not saved: {exc}", field="keychain") from None
        old = self._read_record_or_none() if replacing else self._read_record()
        try:
            self._write_record({"version": RECORD_VERSION, "ref": ref, "ciphertext": ciphertext.decode("ascii")})
        except OSError as exc:  # atomic replace: the old file, if any, is still the one on disk
            kc.delete_key(ref)
            raise KalshiError(500, f"The Kalshi key file could not be written ({type(exc).__name__}).",
                              field="keystore") from None
        try:
            self._decrypt(self._read_record())
        except KalshiError:
            with suppress(OSError):  # the new file landed but does not open: put back what was there
                if old is None:
                    self._path.unlink(missing_ok=True)
                else:
                    self._write_record(old)
            kc.delete_key(ref)
            raise KalshiError(500, "The saved Kalshi key did not read back; the earlier state was kept.",
                              field="keystore") from None
        if old is not None:
            self._release(old.get("ref"))

    def _decrypt(self, record):
        from cryptography.fernet import Fernet, InvalidToken
        kc = _keychain()
        ref = record.get("ref")
        if not isinstance(ref, dict) or not ref.get("account") or not kc.owns(ref, self._dir):
            raise KalshiError(409, "The saved Kalshi key belongs to another folder; Disconnect it and create a new "
                                   "one here.", field="keystore")
        try:
            fernet_key = kc.load_key(ref)
        except kc.KeychainUnavailable as exc:
            raise KalshiError(503, f"The Kalshi key cannot be read: {exc}", field="keychain") from None
        if not fernet_key:
            raise KalshiError(409, "The Kalshi key's keychain entry is gone; Disconnect it and create a new one.",
                              field="keychain")
        try:
            payload = json.loads(Fernet(fernet_key).decrypt(record["ciphertext"].encode("ascii")))
        except (InvalidToken, ValueError, KeyError, AttributeError):
            raise KalshiError(409, "The saved Kalshi key does not decrypt; Disconnect it and create a new one.",
                              field="keystore") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("private_key"), str):
            raise KalshiError(409, "The saved Kalshi key is incomplete; Disconnect it and create a new one.",
                              field="keystore")
        return payload

    def _read_record(self):
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise KalshiError(500, f"The Kalshi key file cannot be read ({type(exc).__name__}).",
                              field="keystore") from None
        try:
            record = json.loads(text)
        except ValueError:
            raise KalshiError(409, "The Kalshi key file is damaged; Disconnect it and create a new one.",
                              field="keystore") from None
        if not isinstance(record, dict) or not record.get("ciphertext") or not isinstance(record.get("ref"), dict):
            raise KalshiError(409, "The Kalshi key file is damaged; Disconnect it and create a new one.",
                              field="keystore")
        return record

    def _read_record_or_none(self):
        try:
            return self._read_record()
        except KalshiError:
            return None

    def _write_record(self, record):
        from hermes_dir_acl import make_user_dir
        from utils import atomic_write_bytes
        make_user_dir(self._dir, mode=0o700, parents=True, exist_ok=True)
        atomic_write_bytes(self._path, json.dumps(record, indent=2).encode("utf-8"), mode=0o600, fsync_dir=True)

    def _release(self, ref):
        """Delete a keychain entry this folder owns. A copied pointer's entry is another folder's to remove."""
        kc = _keychain()
        if isinstance(ref, dict) and ref.get("account") and kc.owns(ref, self._dir):
            kc.delete_key(ref)
