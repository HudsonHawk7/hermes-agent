"""The Kalshi key store: encrypted at rest, owner's default home only, never in config.yaml, env, logs or answers.

Layout under test: ``<owner home>/kalshi_desk/live/credentials.json`` holds a Fernet ciphertext plus a
non-secret pointer to the OS keychain entry that holds the Fernet key (``agent.vault_keychain``). The keychain
is an in-memory stand-in (conftest), the homes are temp directories.
"""
from __future__ import annotations

import base64
import json
import logging
import os

import pytest

from plugins.kalshi_desk import keystore, owner, signing
from plugins.kalshi_desk.errors import KalshiError


def _store_text(home):
    return (home / "kalshi_desk" / "live" / "credentials.json").read_text(encoding="utf-8")


def test_saved_key_is_encrypted_at_rest_and_comes_back_usable(homes, keychain, ed25519_pem, key_id):
    root, _bot = homes
    key, pem = ed25519_pem
    store = keystore.KeyStore(root)
    assert store.presence() == {"api_key_id": "not set", "private_key": "not set"}

    assert store.save(key_id, pem) == {"api_key_id": "set", "private_key": "set"}
    assert store.presence() == {"api_key_id": "set", "private_key": "set"}

    on_disk = _store_text(root)
    body = pem.split("-----")[2].strip().replace("\n", "")
    assert key_id not in on_disk
    assert body[:32] not in on_disk and "PRIVATE KEY" not in on_disk
    # the Fernet key is in the keychain, not beside the ciphertext
    record = json.loads(on_disk)
    stored_fernet_keys = list(keychain.entries.values())
    assert len(stored_fernet_keys) == 1
    assert stored_fernet_keys[0] not in on_disk
    assert record["ref"]["service"] == keystore.SERVICE

    creds = store.credentials()
    assert creds.api_key_id == key_id
    sig = signing.sign(creds.key, "1GET/trade-api/v2/portfolio/balance")
    key.public_key().verify(base64.b64decode(sig), b"1GET/trade-api/v2/portfolio/balance")


def test_credentials_never_print_their_contents(homes, keychain, ed25519_pem, key_id):
    root, _bot = homes
    store = keystore.KeyStore(root)
    store.save(key_id, ed25519_pem[1])
    creds = store.credentials()
    for text in (repr(creds), str(creds), repr(store), str(vars(store)) if hasattr(store, "__dict__") else ""):
        assert key_id not in text and "PRIVATE KEY" not in text


def test_rsa_key_round_trips_too(homes, keychain, rsa_pem, key_id):
    # an RSA PEM (~1.7 KB) is bigger than a Windows Credential Manager blob allows; only the 44-byte Fernet key
    # goes to the keychain, so the size of the private key does not matter
    root, _bot = homes
    store = keystore.KeyStore(root)
    store.save(key_id, rsa_pem[1])
    assert signing.key_type(store.credentials().key) == "rsa"
    assert all(len(value) < 100 for value in keychain.entries.values())


def test_saving_again_replaces_the_key_and_drops_the_old_keychain_entry(homes, keychain, ed25519_pem, rsa_pem, key_id):
    root, _bot = homes
    store = keystore.KeyStore(root)
    store.save(key_id, ed25519_pem[1])
    store.save("second-key-id", rsa_pem[1])
    assert len(keychain.entries) == 1
    creds = store.credentials()
    assert creds.api_key_id == "second-key-id" and signing.key_type(creds.key) == "rsa"


def test_clear_removes_the_file_and_the_keychain_entry(homes, keychain, ed25519_pem, key_id):
    root, _bot = homes
    store = keystore.KeyStore(root)
    store.save(key_id, ed25519_pem[1])
    assert store.clear() == {"api_key_id": "not set", "private_key": "not set"}
    assert keychain.entries == {}
    assert not (root / "kalshi_desk" / "live" / "credentials.json").exists()
    with pytest.raises(KalshiError) as exc:
        store.credentials()
    assert exc.value.status == 409


def test_a_bad_key_is_refused_and_nothing_is_written(homes, keychain, key_id):
    root, _bot = homes
    store = keystore.KeyStore(root)
    with pytest.raises(KalshiError):
        store.save(key_id, "-----BEGIN PRIVATE KEY-----\nnot-a-key\n-----END PRIVATE KEY-----\n")
    assert keychain.entries == {}
    assert store.presence() == {"api_key_id": "not set", "private_key": "not set"}


@pytest.mark.parametrize("bad_id", ["", "   ", "id with spaces", "id\r\nX-Injected: 1", "x" * 200])
def test_a_bad_key_id_is_refused_without_echoing_it(homes, keychain, ed25519_pem, bad_id):
    root, _bot = homes
    with pytest.raises(KalshiError) as exc:
        keystore.KeyStore(root).save(bad_id, ed25519_pem[1])
    if bad_id.strip():
        assert bad_id not in str(exc.value)
    assert keychain.entries == {}


def test_no_keychain_means_no_save_and_no_plain_text_fallback(homes, no_keychain, ed25519_pem, key_id):
    root, _bot = homes
    store = keystore.KeyStore(root)
    with pytest.raises(KalshiError) as exc:
        store.save(key_id, ed25519_pem[1])
    assert exc.value.status == 503
    assert "keychain" in str(exc.value)
    assert not (root / "kalshi_desk" / "live" / "credentials.json").exists()
    written = [p for p in root.rglob("*") if p.is_file() and p.name != "config.yaml"]
    assert written == []


def test_a_bot_profile_home_is_refused_before_anything_is_read(homes, keychain, ed25519_pem, key_id):
    root, bot = homes
    keystore.KeyStore(root).save(key_id, ed25519_pem[1])
    # even a copied credentials file (profile clone --clone-all copies the home) does not make it the bot's key
    (bot / "kalshi_desk" / "live").mkdir(parents=True)
    (bot / "kalshi_desk" / "live" / "credentials.json").write_text(_store_text(root), encoding="utf-8")
    with pytest.raises(KalshiError) as exc:
        keystore.KeyStore(bot)
    assert exc.value.status == 403


def test_a_credentials_file_moved_from_another_folder_is_not_used(homes, keychain, ed25519_pem, key_id, tmp_path,
                                                                  monkeypatch):
    root, _bot = homes
    keystore.KeyStore(root).save(key_id, ed25519_pem[1])
    other = tmp_path / "other-root"
    (other / "kalshi_desk" / "live").mkdir(parents=True)
    (other / "config.yaml").write_text("{}\n", encoding="utf-8")
    (other / "kalshi_desk" / "live" / "credentials.json").write_text(_store_text(root), encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(other))
    with pytest.raises(KalshiError) as exc:
        keystore.KeyStore(other).credentials()
    assert exc.value.status == 409


@pytest.mark.parametrize("where", ["random-dir", "profiles-dot"])
def test_a_folder_that_is_not_the_default_home_is_refused(homes, tmp_path, where):
    path = tmp_path / "elsewhere" if where == "random-dir" else homes[0] / "profiles" / ".hidden"
    path.mkdir(parents=True)
    with pytest.raises(KalshiError):
        owner.require_owner_home(path)


def test_owner_home_is_the_default_profile(homes):
    root, bot = homes
    assert owner.require_owner_home(root) == root
    with pytest.raises(KalshiError):
        owner.require_owner_home(bot)


def test_the_key_never_reaches_env_or_logs(homes, keychain, ed25519_pem, key_id, caplog):
    root, _bot = homes
    pem = ed25519_pem[1]
    before = dict(os.environ)
    with caplog.at_level(logging.DEBUG):
        store = keystore.KeyStore(root)
        store.save(key_id, pem)
        store.credentials()
        store.presence()
        store.clear()
    body = pem.split("-----")[2].strip().splitlines()[0]
    assert dict(os.environ) == before
    for record in caplog.records:
        text = record.getMessage()
        assert key_id not in text and body not in text
