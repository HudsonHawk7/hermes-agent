"""The Kalshi key store: the desk makes its own key pair, keeps the private half encrypted at rest under the owner's
default home, and never takes a private key from anywhere else (owner ruling 12/3: no pasted or downloaded key).

Layout under test: ``<owner home>/kalshi_desk/live/credentials.json`` holds a Fernet ciphertext plus a
non-secret pointer to the OS keychain entry that holds the Fernet key (``agent.vault_keychain``). The keychain
is an in-memory stand-in (conftest), the homes are temp directories.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization

from plugins.kalshi_desk import keystore, owner, signing
from plugins.kalshi_desk.errors import KalshiError

PUBLIC_ONLY = {"public_key_pem", "fingerprint", "key_type", "created_ts"}


def _store_text(home, environment="live"):
    return (home / "kalshi_desk" / environment / "credentials.json").read_text(encoding="utf-8")


def _private_pem(store):
    return store.credentials().key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                 serialization.NoEncryption()).decode("ascii")


def _connected(root, key_id):
    store = keystore.KeyStore(root)
    made = store.generate()
    store.set_key_id(key_id)
    return store, made


def test_generate_makes_an_ed25519_pair_and_answers_only_the_public_half(homes, keychain, key_id):
    root, _bot = homes
    store = keystore.KeyStore(root)
    assert store.presence() == {"api_key_id": "not set", "private_key": "not set"}
    made = store.generate()
    assert set(made) == PUBLIC_ONLY
    assert made["key_type"] == "ed25519"
    assert made["public_key_pem"].startswith("-----BEGIN PUBLIC KEY-----\n")
    assert made["public_key_pem"].rstrip().endswith("-----END PUBLIC KEY-----")
    assert "PRIVATE" not in json.dumps(made)
    assert re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", made["fingerprint"])
    assert store.presence() == {"api_key_id": "not set", "private_key": "set"}
    assert store.connected() is False
    store.set_key_id(key_id)
    assert store.presence() == {"api_key_id": "set", "private_key": "set"} and store.connected() is True


def test_the_private_key_is_encrypted_at_rest_and_signs_for_the_public_key_shown(homes, keychain, key_id):
    root, _bot = homes
    store, made = _connected(root, key_id)
    on_disk = _store_text(root)
    pem = _private_pem(store)
    assert key_id not in on_disk and "PRIVATE KEY" not in on_disk and "PUBLIC KEY" not in on_disk
    for line in pem.splitlines()[1:-1]:
        assert line not in on_disk
    record = json.loads(on_disk)
    assert record["version"] == 2 and record["ref"]["service"] == keystore.SERVICE
    stored_fernet_keys = list(keychain.entries.values())
    assert len(stored_fernet_keys) == 1 and stored_fernet_keys[0] not in on_disk
    creds = store.credentials()
    assert creds.api_key_id == key_id
    public = serialization.load_pem_public_key(made["public_key_pem"].encode("ascii"))
    public.verify(base64.b64decode(signing.sign(creds.key, "1GET/trade-api/v2/portfolio/balance")),
                  b"1GET/trade-api/v2/portfolio/balance")


def test_the_account_view_derives_the_public_key_and_never_carries_a_secret(homes, keychain, key_id):
    root, _bot = homes
    store = keystore.KeyStore(root)
    assert store.account()["state"] == "none"
    made = store.generate()
    view = store.account()
    assert (view["state"], view["api_key_id_saved"], view["scopes_text"]) == ("key_made", False, None)
    assert (view["public_key_pem"], view["fingerprint"], view["key_type"], view["created_ts"]) == (
        made["public_key_pem"], made["fingerprint"], "ed25519", made["created_ts"])
    store.set_key_id(key_id)
    view = store.account()
    assert (view["state"], view["api_key_id_saved"], view["can_trade"]) == ("connected", True, None)
    assert view["scopes_text"] == "Kalshi did not say what this key may do."
    text = json.dumps(view)
    assert key_id not in text and "PRIVATE" not in text
    for line in _private_pem(store).splitlines()[1:-1]:
        assert line not in text


def test_a_saved_key_is_replaced_only_when_asked(homes, keychain, key_id):
    root, _bot = homes
    store, made = _connected(root, key_id)
    with pytest.raises(KalshiError) as exc:
        store.generate()
    assert exc.value.status == 409 and str(exc.value) == (
        "A Kalshi production key is already saved on this desk. Creating a new one disconnects this one until the "
        "new public key is registered on Kalshi; confirm to replace it.")
    assert store.account()["fingerprint"] == made["fingerprint"] and store.connected() is True
    again = store.generate(replace=True)
    assert again["fingerprint"] != made["fingerprint"]
    assert store.account()["state"] == "key_made", "the new pair has no Key ID until Kalshi gives one"
    assert len(keychain.entries) == 1, "the old keychain entry is released"


@pytest.mark.parametrize("scopes,allowed,words", [
    (["read"], False, "Can read your account. Cannot place orders."),
    (["read", "write"], True, "Can read and trade."),
    (["read::portfolio_balance", "write::trade"], True, "Can read and trade."),
    (None, None, "Kalshi did not say what this key may do."),
])
def test_what_the_last_test_learned_is_kept_with_the_key(homes, keychain, key_id, scopes, allowed, words):
    root, _bot = homes
    store, _made = _connected(root, key_id)
    assert store.record_test(True, "Connected. Cash $187.92.", scopes, store.identity()) is True
    view = store.account()
    assert (view["can_trade"], view["scopes_text"], view["test_ok"]) == (allowed, words, True)
    assert view["test_message"] == "Connected. Cash $187.92." and view["tested_ts"]
    assert store.can_trade() is allowed
    assert "Connected" not in _store_text(root), "the test result is inside the ciphertext too"


def test_a_test_of_a_key_that_changed_while_it_ran_is_not_kept(homes, keychain, key_id):
    root, _bot = homes
    store, _made = _connected(root, key_id)
    tested = store.identity()
    store.set_key_id("another-key-id")
    assert store.record_test(True, "Connected.", ["read", "write"], tested) is False
    assert store.account()["tested_ts"] is None
    tested = store.identity()
    store.generate(replace=True)
    store.set_key_id("another-key-id")
    assert store.record_test(True, "Connected.", ["read", "write"], tested) is False, "same Key ID, new key pair"


def test_a_new_key_id_is_untested(homes, keychain, key_id):
    root, _bot = homes
    store, _made = _connected(root, key_id)
    store.record_test(True, "Connected.", ["read"], store.identity())
    store.set_key_id("second-key-id")
    view = store.account()
    assert (view["scopes"], view["tested_ts"], view["can_trade"]) == (None, None, None)
    assert store.credentials().api_key_id == "second-key-id"


def test_a_key_id_needs_a_key_made_here_first(homes, keychain, key_id):
    root, _bot = homes
    with pytest.raises(KalshiError) as exc:
        keystore.KeyStore(root).set_key_id(key_id)
    assert exc.value.status == 409 and str(exc.value) == "Create a key on this computer first (step 1)."
    assert keychain.entries == {}


@pytest.mark.parametrize("bad_id", ["", "   ", "id with spaces", "id\r\nX-Injected: 1", "x" * 200, None, 7])
def test_a_bad_key_id_is_refused_without_echoing_it(homes, keychain, bad_id):
    root, _bot = homes
    store = keystore.KeyStore(root)
    store.generate()
    with pytest.raises(KalshiError) as exc:
        store.set_key_id(bad_id)
    assert exc.value.status == 400
    if isinstance(bad_id, str) and bad_id.strip():
        assert bad_id not in str(exc.value)
    assert store.presence()["api_key_id"] == "not set"


def test_credentials_without_a_key_id_are_refused(homes, keychain):
    root, _bot = homes
    store = keystore.KeyStore(root)
    store.generate()
    with pytest.raises(KalshiError) as exc:
        store.credentials()
    assert exc.value.status == 409 and str(exc.value) == "Paste the Key ID Kalshi shows you first."


def test_credentials_never_print_their_contents(homes, keychain, key_id):
    root, _bot = homes
    store, _made = _connected(root, key_id)
    creds = store.credentials()
    for text in (repr(creds), str(creds), repr(store)):
        assert key_id not in text and "PRIVATE KEY" not in text


def test_clear_removes_the_file_and_the_keychain_entry(homes, keychain, key_id):
    root, _bot = homes
    store, _made = _connected(root, key_id)
    assert store.clear() == {"api_key_id": "not set", "private_key": "not set"}
    assert keychain.entries == {}
    assert not (root / "kalshi_desk" / "live" / "credentials.json").exists()
    with pytest.raises(KalshiError) as exc:
        store.credentials()
    assert exc.value.status == 409


def test_a_key_pasted_in_by_an_earlier_build_is_never_used(homes, keychain, ed25519_pem, key_id):
    """The record the old paste route wrote (version 1: key id and PEM, no origin). It counts as damaged, says why
    in words, and Disconnect still removes it."""
    from agent import vault_keychain
    root, _bot = homes
    folder = root / "kalshi_desk" / "live"
    folder.mkdir(parents=True)
    fernet_key = Fernet.generate_key()
    ref = {**vault_keychain.new_ref(folder), "service": keystore.SERVICE}
    vault_keychain.store_key(ref, fernet_key)
    ciphertext = Fernet(fernet_key).encrypt(json.dumps({"api_key_id": key_id, "private_key": ed25519_pem[1]}).encode())
    (folder / "credentials.json").write_text(json.dumps({"version": 1, "ref": ref,
                                                         "ciphertext": ciphertext.decode("ascii")}), encoding="utf-8")
    store = keystore.KeyStore(root)
    assert store.presence() == {"api_key_id": "damaged", "private_key": "damaged"}
    assert store.connected() is False
    view = store.account()
    assert (view["state"], view["problem"]) == ("damaged", keystore.PASTED)
    assert view["public_key_pem"] is None
    with pytest.raises(KalshiError) as exc:
        store.credentials()
    assert str(exc.value) == keystore.PASTED
    with pytest.raises(KalshiError):
        store.generate()  # still there: replacing it is the owner's confirmed choice
    store.clear()
    assert store.presence()["private_key"] == "not set" and keychain.entries == {}


def test_no_keychain_means_no_key_and_no_plain_text_fallback(homes, no_keychain):
    root, _bot = homes
    store = keystore.KeyStore(root)
    with pytest.raises(KalshiError) as exc:
        store.generate()
    assert exc.value.status == 503 and "keychain" in str(exc.value)
    assert not (root / "kalshi_desk" / "live" / "credentials.json").exists()
    written = [p for p in root.rglob("*") if p.is_file() and p.name != "config.yaml"]
    assert written == []


def test_a_bot_profile_home_is_refused_before_anything_is_read(homes, keychain, key_id):
    root, bot = homes
    _connected(root, key_id)
    # even a copied credentials file (profile clone --clone-all copies the home) does not make it the bot's key
    (bot / "kalshi_desk" / "live").mkdir(parents=True)
    (bot / "kalshi_desk" / "live" / "credentials.json").write_text(_store_text(root), encoding="utf-8")
    with pytest.raises(KalshiError) as exc:
        keystore.KeyStore(bot)
    assert exc.value.status == 403


def test_a_credentials_file_moved_from_another_folder_is_not_used(homes, keychain, key_id, tmp_path, monkeypatch):
    root, _bot = homes
    _connected(root, key_id)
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


def test_the_key_never_reaches_env_or_logs(homes, keychain, key_id, caplog):
    root, _bot = homes
    before = dict(os.environ)
    with caplog.at_level(logging.DEBUG):
        store, _made = _connected(root, key_id)
        pem = _private_pem(store)
        store.account()
        store.presence()
        store.record_test(True, "Connected.", ["read"], store.identity())
        store.clear()
    assert dict(os.environ) == before
    for record in caplog.records:
        text = record.getMessage()
        assert key_id not in text
        for line in pem.splitlines()[1:-1]:
            assert line not in text


def test_the_store_has_no_way_to_take_a_private_key_in():
    assert not hasattr(keystore.KeyStore, "save")
    assert not hasattr(keystore.KeyStore, "import_key")
    import inspect
    for name, member in inspect.getmembers(keystore.KeyStore, inspect.isfunction):
        if not name.startswith("_"):
            assert not {"private_key", "pem", "private_key_pem"} & set(inspect.signature(member).parameters), name
