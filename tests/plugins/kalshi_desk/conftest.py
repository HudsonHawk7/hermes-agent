"""Shared fixtures for the Kalshi connector tests.

Every home is a temp directory laid out the way Hermes lays out a root and its named profiles. The OS keychain
is an in-memory stand-in behind ``agent.vault_keychain.os_keyring``, so the real keychain module runs and no
real credential store is touched. Keys are generated per test and never leave the process.
"""
from __future__ import annotations

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa


class MemoryKeychain:
    """Duck-types the keyring backend calls ``agent.vault_keychain`` makes."""

    name = "test memory keychain"

    def __init__(self):
        self.entries = {}

    def get_password(self, service, account):
        return self.entries.get((service, account))

    def set_password(self, service, account, password):
        self.entries[(service, account)] = password

    def delete_password(self, service, account):
        if self.entries.pop((service, account), None) is None:
            raise KeyError("no such entry")


@pytest.fixture(autouse=True)
def no_real_keychain(monkeypatch):
    """No test reaches the machine's own credential store: without ``keychain`` (an in-memory one) the keychain is
    unreachable, whatever the test venv has installed."""
    from agent import vault_keychain

    def unreachable():
        raise vault_keychain.KeychainUnavailable("the real OS keychain is not used in tests")
    monkeypatch.setattr(vault_keychain, "os_keyring", unreachable)


class _NeverStarted:
    def start(self):
        pass


@pytest.fixture(autouse=True)
def no_cup_runner_thread(monkeypatch):
    """Loading ``plugin_api.py`` starts the Kalshi Cup runner's thread (``cup.runner.ensure_running``). In tests that
    thread is made and never started, so no route test leaves a runner ticking on the feed or holding the cup lock.
    Only the runner's thread, by its name: every other context thread (the feed's) is the real one, and the runner's
    own tests pass their own thread factories. The plugin loads under a fresh package alias per test, so the patch
    sits on the helper it imports, not on a module attribute."""
    from agent import memory_provider
    from plugins.kalshi_desk.cup.runner import THREAD_NAME
    real = memory_provider.spawn_context_thread

    def spawn(target, *, name, **kwargs):
        return _NeverStarted() if name == THREAD_NAME else real(target, name=name, **kwargs)
    monkeypatch.setattr(memory_provider, "spawn_context_thread", spawn)


@pytest.fixture
def keychain(monkeypatch):
    from agent import vault_keychain
    backend = MemoryKeychain()
    monkeypatch.setattr(vault_keychain, "os_keyring", lambda: backend)
    return backend


@pytest.fixture
def no_keychain(monkeypatch):
    from agent import vault_keychain

    def unavailable():
        raise vault_keychain.KeychainUnavailable("the keychain feature is not installed (test)")
    monkeypatch.setattr(vault_keychain, "os_keyring", unavailable)


@pytest.fixture
def homes(tmp_path, monkeypatch):
    """``(owner_home, bot_home)``: a Hermes root (the default profile) and one named profile under it."""
    root = tmp_path / "hermes-root"
    bot = root / "profiles" / "somebot"
    bot.mkdir(parents=True)
    (root / "config.yaml").write_text("{}\n", encoding="utf-8")
    (bot / "config.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root, bot


@pytest.fixture
def ed25519_pem():
    key = ed25519.Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode("ascii")
    return key, pem


@pytest.fixture
def rsa_pem():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                            serialization.NoEncryption()).decode("ascii")
    return key, pem


@pytest.fixture
def key_id():
    return "a952bcbe-ec3b-4b5b-b8f9-11dae589608c"


@pytest.fixture
def connect(keychain, key_id):
    """Connects an owner's desk the only way the desk allows: it makes its own key pair, then stores the Key ID
    Kalshi would show. Returns the public key, to check signatures with. Needs the in-memory keychain."""
    from plugins.kalshi_desk import keystore

    def connected(home, environment="production", api_key_id=None):
        store = keystore.KeyStore(home, environment)
        made = store.generate(replace=True)
        store.set_key_id(api_key_id or key_id)
        return serialization.load_pem_public_key(made["public_key_pem"].encode("ascii"))
    return connected
