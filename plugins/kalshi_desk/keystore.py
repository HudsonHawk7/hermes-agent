"""The Kalshi API key, encrypted at rest under the owner's default home.

``<home>/kalshi_desk/live/credentials.json`` (``kalshi_desk/demo/`` for Kalshi's demo environment, a separate key
that never mixes with the production one) holds a Fernet ciphertext of the key id and private key, plus a
non-secret pointer to an OS keychain entry (``agent.vault_keychain``) holding the Fernet key. Only that 44-byte
key goes to the keychain: an RSA private key PEM is larger than a Windows Credential Manager entry allows.

Why not ``agent.vault_store.VaultStore``: its items are browser-autofill kinds (login/payment/address), the
model sees their handles and metadata, and the browser fill path can type a login's password into a page.
A trading key must not be reachable that way, so only the keychain half is shared.

No keychain reachable (no ``keyring`` package, headless box) means no save: the key is never written in plain
text and never written beside its own decryption key.

The key never goes to config.yaml, os.environ, a subprocess, a log line or an answer. ``presence`` is the only
read the pane gets: "set", "not set", or "damaged".
"""
from __future__ import annotations

import json
import re
from contextlib import suppress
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
_KEY_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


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


def _presence(present):
    value = present if isinstance(present, str) else (SET if present else NOT_SET)
    return {"api_key_id": value, "private_key": value}


def _check_key_id(api_key_id):
    text = api_key_id.strip() if isinstance(api_key_id, str) else ""
    if not _KEY_ID.fullmatch(text):
        raise KalshiError(400, "the API key id is not a Kalshi key id (letters, digits, - and _ only)",
                          field="api_key_id")
    return text


def subdir(environment):
    """The folder (under the owner's home) for one Kalshi environment. An unknown name is refused, never mapped."""
    if not isinstance(environment, str) or environment not in SUBDIRS:
        raise KalshiError(400, f"the Kalshi environment is one of {', '.join(SUBDIRS)}", field="environment")
    return SUBDIRS[environment]


class KeyStore:
    def __init__(self, home, environment="production"):
        self._home = require_owner_home(home)
        self._dir = self._home / subdir(environment)
        self._path = self._dir / FILENAME

    def __repr__(self):
        return "<Kalshi key store>"

    def presence(self):
        """"set", "not set", or "damaged" (a key file is there but cannot be read): never the key itself."""
        try:
            record = self._read_record()
        except KalshiError:
            return _presence(DAMAGED)
        return _presence(record is not None)

    def save(self, api_key_id, private_key_pem):
        from cryptography.fernet import Fernet

        from . import signing
        key_id = _check_key_id(api_key_id)
        pem = private_key_pem if isinstance(private_key_pem, str) else ""
        signing.load_private_key(pem)  # refuse a key Kalshi would not take before anything is stored
        kc = _keychain()
        fernet_key = Fernet.generate_key()
        ciphertext = Fernet(fernet_key).encrypt(
            json.dumps({"api_key_id": key_id, "private_key": pem}).encode("utf-8"))
        ref = {**kc.new_ref(self._dir), "service": SERVICE}
        try:
            kc.store_key(ref, fernet_key)
        except kc.KeychainUnavailable as exc:
            raise KalshiError(503, f"the Kalshi key was not saved: {exc}", field="keychain") from None
        old = self._read_record_or_none()
        try:
            self._write_record({"version": 1, "ref": ref, "ciphertext": ciphertext.decode("ascii")})
        except OSError as exc:  # atomic replace: the old file, if any, is still the one on disk
            kc.delete_key(ref)
            raise KalshiError(500, f"the Kalshi key file could not be written ({type(exc).__name__})",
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
            raise KalshiError(500, "the saved Kalshi key did not read back; the earlier state was kept",
                              field="keystore") from None
        if old is not None:
            self._release(old.get("ref"))
        return _presence(True)

    def clear(self):
        record = self._read_record_or_none()
        self._path.unlink(missing_ok=True)
        if record is not None:
            self._release(record.get("ref"))
        return _presence(False)

    def credentials(self):
        """For the connector's signing only. Never put the result in an answer, a log, or the environment."""
        record = self._read_record()
        if record is None:
            raise KalshiError(409, "no Kalshi key is saved on this desk", field="api_key_id")
        payload = self._decrypt(record)
        from . import signing
        return Credentials(payload["api_key_id"], signing.load_private_key(payload["private_key"]))

    def _decrypt(self, record):
        from cryptography.fernet import Fernet, InvalidToken
        kc = _keychain()
        ref = record.get("ref")
        if not isinstance(ref, dict) or not ref.get("account") or not kc.owns(ref, self._dir):
            raise KalshiError(409, "the saved Kalshi key belongs to another folder; enter the key again here",
                              field="api_key_id")
        try:
            fernet_key = kc.load_key(ref)
        except kc.KeychainUnavailable as exc:
            raise KalshiError(503, f"the Kalshi key cannot be read: {exc}", field="keychain") from None
        if not fernet_key:
            raise KalshiError(409, "the Kalshi key's keychain entry is gone; enter the key again", field="keychain")
        try:
            payload = json.loads(Fernet(fernet_key).decrypt(record["ciphertext"].encode("ascii")))
        except (InvalidToken, ValueError, KeyError, AttributeError):
            raise KalshiError(409, "the saved Kalshi key does not decrypt; enter the key again",
                              field="keystore") from None
        if not isinstance(payload, dict) or not payload.get("api_key_id") or not payload.get("private_key"):
            raise KalshiError(409, "the saved Kalshi key is incomplete; enter the key again", field="keystore")
        return payload

    def _read_record(self):
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise KalshiError(500, f"the Kalshi key file cannot be read ({type(exc).__name__})",
                              field="keystore") from None
        try:
            record = json.loads(text)
        except ValueError:
            raise KalshiError(409, "the Kalshi key file is damaged; enter the key again", field="keystore") from None
        if not isinstance(record, dict) or not record.get("ciphertext") or not isinstance(record.get("ref"), dict):
            raise KalshiError(409, "the Kalshi key file is damaged; enter the key again", field="keystore")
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
