"""The desk seal: config.yaml alone can never arm live orders or raise a cap.

``kalshi.live_orders_enabled`` and both caps stay in the settings store (config.yaml), where the desk's toggle
writes them. A send also needs a seal: an HMAC over switch + caps + owner home, keyed by a secret in the OS
keychain, written only by ``seal.seal_from_desk`` (the function the owner's desk route calls on a person's click).
Config values with no matching seal are OFF, and the refusal says so. Turning OFF by config still works.

What this does NOT stop: a process running as the same OS user can read the keychain secret or call
``seal_from_desk`` itself. It stops config edits and ``hermes config set`` from arming the desk.
"""
from __future__ import annotations

import json
import shutil

import pytest

from plugins.kalshi_desk import keystore, live, seal, settings
from plugins.kalshi_desk.errors import KalshiError
from tests.plugins.kalshi_desk.test_kalshi_connector import LIVE_ON, T0, TICKER, FakeTransport, created, write_config


@pytest.fixture
def owner(homes, keychain, connect):
    root, _bot = homes
    connect(root)
    write_config(root, LIVE_ON)

    def connector(*answers):
        transport = FakeTransport(*answers)
        return live.Connector(transport=transport, now=lambda: T0), transport
    connector.root = root
    return connector


def _order(conn, cid="cid-1"):
    return conn.create_order(client_order_id=cid, ticker=TICKER, side="yes", price_cents=10, count=1)


def _refused_off(conn, transport):
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status == 403
    assert transport.calls == []
    assert conn.journal_rows() == []
    return str(exc.value)


def test_config_alone_cannot_arm_live_orders(owner):
    conn, transport = owner()
    text = _refused_off(conn, transport)
    assert "Live orders are OFF" in text and "owner's desk" in text and "config" in text


def test_hermes_config_set_cannot_arm_live_orders(owner):
    """The same writer ``hermes config set`` runs."""
    from hermes_cli.config import set_config_value
    write_config(owner.root, {})
    for key, text in ((settings.MODE, "live"), (settings.LIVE_ORDERS, "true"), (settings.LIVE_ORDER_CAP, "5"),
                      (settings.LIVE_DAILY_CAP, "8")):
        settings.write_setting(set_config_value, settings.setting_name(key), text)
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_the_desk_seal_arms_matching_config(owner):
    seal.seal_from_desk(owner.root, True, 500, 800)
    conn, transport = owner(created())
    assert _order(conn)["state"] == "accepted"
    assert len(transport.posts()) == 1


@pytest.mark.parametrize("key,value", [(settings.LIVE_ORDER_CAP, 50), (settings.LIVE_DAILY_CAP, 80),
                                       (settings.LIVE_ORDER_CAP, "5.01")])
def test_raising_a_cap_by_config_turns_live_orders_off(owner, key, value):
    seal.seal_from_desk(owner.root, True, 500, 800)
    write_config(owner.root, {"kalshi": {**LIVE_ON["kalshi"], key: value}})
    conn, transport = owner()
    text = _refused_off(conn, transport)
    assert "Live orders are OFF" in text and "do not match" in text


def test_turning_off_by_config_still_works(owner):
    seal.seal_from_desk(owner.root, True, 500, 800)
    write_config(owner.root, {"kalshi": {**LIVE_ON["kalshi"], "live_orders_enabled": False}})
    conn, transport = owner()
    assert "live_orders_enabled is off" in _refused_off(conn, transport)


def test_config_on_while_the_desk_sealed_off_is_off(owner):
    seal.seal_from_desk(owner.root, False, 500, 800)
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_an_edited_seal_file_is_off(owner):
    seal.seal_from_desk(owner.root, True, 500, 800)
    path = owner.root / "kalshi_desk" / "live" / "seal.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["live_order_cap_cents"] = 5000
    path.write_text(json.dumps(record), encoding="utf-8")
    write_config(owner.root, {"kalshi": {**LIVE_ON["kalshi"], settings.LIVE_ORDER_CAP: 50}})
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_a_damaged_seal_file_is_off(owner):
    seal.seal_from_desk(owner.root, True, 500, 800)
    (owner.root / "kalshi_desk" / "live" / "seal.json").write_text("{torn", encoding="utf-8")
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_a_seal_copied_into_another_home_is_off(owner, tmp_path, monkeypatch, connect):
    seal.seal_from_desk(owner.root, True, 500, 800)
    other = tmp_path / "other-root"
    (other / "kalshi_desk" / "live").mkdir(parents=True)
    write_config(other, LIVE_ON)
    monkeypatch.setenv("HERMES_HOME", str(other))
    connect(other)
    shutil.copy(owner.root / "kalshi_desk" / "live" / "seal.json", other / "kalshi_desk" / "live" / "seal.json")
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_a_seal_that_cannot_be_checked_is_off(owner, monkeypatch):
    from agent import vault_keychain
    seal.seal_from_desk(owner.root, True, 500, 800)
    conn, transport = owner()

    def unavailable():
        raise vault_keychain.KeychainUnavailable("not reachable (test)")
    monkeypatch.setattr(vault_keychain, "os_keyring", unavailable)
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_resealing_new_caps_retires_the_old_ones(owner):
    seal.seal_from_desk(owner.root, True, 500, 800)
    seal.seal_from_desk(owner.root, True, 300, 600)
    conn, transport = owner()  # config still says $5 / $8
    assert "do not match" in _refused_off(conn, transport)


def test_only_the_owners_home_can_be_sealed(owner, homes):
    with pytest.raises(KalshiError) as exc:
        seal.seal_from_desk(homes[1], True, 500, 800)
    assert exc.value.status == 403


@pytest.mark.parametrize("enabled,order_cap,daily_cap", [
    (True, None, 800), (True, 500, None), (True, 0, 800), (True, 500, -1), (True, 5.0, 800), (True, "500", 800),
    (True, True, 800), ("yes", 500, 800), (1, 500, 800),
])
def test_sealing_refuses_a_switch_or_cap_that_is_not_exact(owner, enabled, order_cap, daily_cap):
    with pytest.raises(KalshiError) as exc:
        seal.seal_from_desk(owner.root, enabled, order_cap, daily_cap)
    assert exc.value.status == 400
    assert not (owner.root / "kalshi_desk" / "live" / "seal.json").exists()


def test_sealing_off_needs_no_caps(owner):
    seal.seal_from_desk(owner.root, False, None, None)
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_the_seal_file_holds_no_secret(owner, keychain):
    seal.seal_from_desk(owner.root, True, 500, 800)
    text = (owner.root / "kalshi_desk" / "live" / "seal.json").read_text(encoding="utf-8")
    seal_secrets = [value for (service, _account), value in keychain.entries.items() if service == seal.SERVICE]
    assert len(seal_secrets) == 1 and seal_secrets[0] not in text
    assert seal.SERVICE != keystore.SERVICE


# ---------------------------------------------------------------- replay and re-arm (JocastaNu round 2)

SEAL_PATH = ("kalshi_desk", "live", "seal.json")


def _seal_secrets(keychain):
    return {account: value for (service, account), value in keychain.entries.items() if service == seal.SERVICE}


def _set(key, text):
    from hermes_cli.config import set_config_value
    settings.write_setting(set_config_value, settings.setting_name(key), text)


def test_scenario_a_config_off_read_by_the_connector_then_config_on_stays_off(owner, keychain):
    """Armed at $5/$8; `hermes config set` turns it off; a send reads that; `hermes config set` turns it on."""
    seal.seal_from_desk(owner.root, True, 500, 800)
    _set(settings.LIVE_ORDERS, "false")
    conn, transport = owner()
    assert "live_orders_enabled is off" in _refused_off(conn, transport)
    assert not owner.root.joinpath(*SEAL_PATH).exists() and _seal_secrets(keychain) == {}
    _set(settings.LIVE_ORDERS, "true")
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_scenario_a_config_off_read_by_the_desk_snapshot_then_config_on_stays_off(owner, keychain, monkeypatch):
    """The same, when the read that sees OFF is the owner's desk pane polling its snapshot."""
    from tests.plugins.kalshi_desk.test_kalshi_desk_routes import API_FILE, PREFIX
    import importlib.util
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    spec = importlib.util.spec_from_file_location("kalshi_desk_plugin_api_seal_test", API_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class FakePublic:
        def get_json(self, path, query=None):
            return {"markets": []}

        def spot(self):
            return {"source": "test", "amount": "1"}
    monkeypatch.setattr(module._part("desk"), "PublicClient", FakePublic)
    app = FastAPI()
    app.include_router(module.router, prefix=PREFIX)
    seal.seal_from_desk(owner.root, True, 500, 800)
    _set(settings.LIVE_ORDERS, "false")
    assert TestClient(app).get(PREFIX + "/snapshot").status_code == 200
    assert not owner.root.joinpath(*SEAL_PATH).exists() and _seal_secrets(keychain) == {}
    _set(settings.LIVE_ORDERS, "true")
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_a_lower_cap_read_by_the_connector_revokes_so_raising_it_back_stays_off(owner, keychain):
    seal.seal_from_desk(owner.root, True, 500, 800)
    _set(settings.LIVE_ORDER_CAP, "3")
    conn, transport = owner()
    assert "do not match" in _refused_off(conn, transport)
    _set(settings.LIVE_ORDER_CAP, "5")
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)
    assert _seal_secrets(keychain) == {}


@pytest.mark.parametrize("later", [(False, None, None), (True, 300, 600), (True, 500, 800)],
                         ids=["desk-disarm", "desk-lowers-caps", "desk-reseals-same-caps"])
def test_scenario_b_an_old_seal_copy_never_verifies_after_any_later_seal(owner, keychain, later):
    """A file tool copies seal.json while armed at $5/$8; the desk seals again; the copy is put back and config is
    set to the copy's values. Every seal rotates the secret, so the copy's MAC no longer checks out."""
    path = owner.root.joinpath(*SEAL_PATH)
    seal.seal_from_desk(owner.root, True, 500, 800)
    copy = path.read_bytes()
    seal.seal_from_desk(owner.root, *later)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(copy)
    write_config(owner.root, LIVE_ON)
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_every_seal_rotates_the_secret_and_desk_off_deletes_it(owner, keychain):
    seal.seal_from_desk(owner.root, True, 500, 800)
    first = _seal_secrets(keychain)
    seal.seal_from_desk(owner.root, True, 500, 800)
    second = _seal_secrets(keychain)
    assert len(first) == len(second) == 1 and first != second
    seal.seal_from_desk(owner.root, False, None, None)
    assert _seal_secrets(keychain) == {}
    assert not owner.root.joinpath(*SEAL_PATH).exists()


def test_desk_off_that_cannot_remove_the_secret_says_so(owner, monkeypatch):
    from agent import vault_keychain
    seal.seal_from_desk(owner.root, True, 500, 800)

    def unavailable():
        raise vault_keychain.KeychainUnavailable("not reachable (test)")
    monkeypatch.setattr(vault_keychain, "os_keyring", unavailable)
    with pytest.raises(KalshiError) as exc:
        seal.seal_from_desk(owner.root, False, None, None)
    assert exc.value.status == 503 and "keychain" in str(exc.value)
    assert not owner.root.joinpath(*SEAL_PATH).exists()


# ---------------------------------------------------------------- the desk's own arm / off (JocastaNu round 3)

def _writer():
    from hermes_cli.config import set_config_value
    return set_config_value


def _read(root):
    import hermes_yaml
    return hermes_yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8")) or {}


def test_arm_from_desk_writes_config_first_then_seals(owner, keychain):
    write_config(owner.root, {})
    answer = seal.arm_from_desk(owner.root, _writer(), 500, 800)
    assert answer["armed"] is True
    section = _read(owner.root)["kalshi"]
    assert section["live_orders_enabled"] is True
    assert settings.live_cap_cents(_read(owner.root), settings.LIVE_ORDER_CAP) == 500
    assert settings.live_cap_cents(_read(owner.root), settings.LIVE_DAILY_CAP) == 800
    conn, _transport = owner(created())
    assert _order(conn)["state"] == "accepted"


def test_arm_needs_a_saved_key(homes, keychain):
    root, _bot = homes
    write_config(root, {})
    with pytest.raises(KalshiError) as exc:
        seal.arm_from_desk(root, _writer(), 500, 800)
    assert exc.value.status == 409 and "key" in str(exc.value)
    assert settings.live_orders_on(_read(root)) is False
    assert not root.joinpath(*SEAL_PATH).exists()


@pytest.mark.parametrize("caps", [(None, 800), (500, None), (0, 800), (500, -1), ("5", 800), (5.0, 800)])
def test_arm_refuses_caps_that_are_not_exact_and_writes_nothing(owner, caps):
    write_config(owner.root, {})
    with pytest.raises(KalshiError) as exc:
        seal.arm_from_desk(owner.root, _writer(), *caps)
    assert exc.value.status == 400
    assert _read(owner.root) == {}
    assert not owner.root.joinpath(*SEAL_PATH).exists()


def test_the_desks_own_off_revokes_so_config_on_with_no_read_in_between_stays_off(owner, keychain):
    """Round 3 P3: OFF and back ON by config with no send or snapshot in between re-armed. The desk's OFF must
    revoke by itself, not through a later read."""
    seal.arm_from_desk(owner.root, _writer(), 500, 800)
    answer = seal.disarm_from_desk(owner.root, _writer())
    assert answer["armed"] is False
    assert settings.live_orders_on(_read(owner.root)) is False
    assert not owner.root.joinpath(*SEAL_PATH).exists() and _seal_secrets(keychain) == {}
    assert settings.mode_is_live(_read(owner.root)) is False, "the desk's off is Paper"
    _set(settings.MODE, "live")  # no read between the desk's OFF and these
    _set(settings.LIVE_ORDERS, "true")
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


def test_disarm_is_off_even_when_the_config_write_fails(owner, keychain):
    seal.arm_from_desk(owner.root, _writer(), 500, 800)

    def refusing(name, text):
        raise SystemExit(1)
    with pytest.raises(KalshiError):
        seal.disarm_from_desk(owner.root, refusing)
    assert not owner.root.joinpath(*SEAL_PATH).exists() and _seal_secrets(keychain) == {}
    conn, transport = owner()
    assert "Live orders are OFF" in _refused_off(conn, transport)


@pytest.mark.parametrize("lock,survives", [("real", True), ("noop", False)])
def test_a_poll_cannot_destroy_an_arm_in_progress(owner, keychain, monkeypatch, lock, survives):
    """A snapshot poll reads config (still OFF) just before the owner's arm writes it, and settles just after.
    With the seal lock the poll's read and settle are one step the arm waits out; without it the poll revokes the
    seal the click just made."""
    import threading
    from contextlib import contextmanager

    write_config(owner.root, {})
    if lock == "noop":
        @contextmanager
        def no_lock(_home):
            yield
        monkeypatch.setattr(seal, "_lock", no_lock)
    poll_read, arm_done = threading.Event(), threading.Event()

    def read_config_then_wait():
        cfg = _read(owner.root)
        poll_read.set()
        # with the real lock the arm cannot finish while the poll holds it, so this times out; without it the arm
        # does finish, and on a loaded machine that can take far longer than a second
        arm_done.wait(1.0 if lock == "real" else 30.0)
        return cfg

    def poll():
        seal.settle(owner.root, read_config_then_wait)

    def arm():
        poll_read.wait(5)
        try:
            seal.arm_from_desk(owner.root, _writer(), 500, 800)
        finally:
            arm_done.set()
    threads = [threading.Thread(target=poll), threading.Thread(target=arm)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    conn, transport = owner(*([created()] if survives else []))
    if survives:
        assert _order(conn)["state"] == "accepted"
    else:
        assert "Live orders are OFF" in _refused_off(conn, transport)


def test_settle_reads_config_inside_the_lock_and_hands_it_back(owner):
    seal.seal_from_desk(owner.root, True, 500, 800)
    cfg, revoked = seal.settle(owner.root, lambda: _read(owner.root))
    assert revoked is None and settings.live_orders_on(cfg)


def test_no_keychain_means_the_desk_cannot_seal(owner, no_keychain):
    with pytest.raises(KalshiError) as exc:
        seal.seal_from_desk(owner.root, True, 500, 800)
    assert exc.value.status == 503
    assert not (owner.root / "kalshi_desk" / "live" / "seal.json").exists()


# ---------------------------------------------------------------- JocastaNu round 4

def test_arm_refuses_when_config_names_another_environment_than_the_click(owner, keychain):
    """The owner clicked Arm on the production desk; config says demo by the time the lock is held."""
    write_config(owner.root, {"kalshi": {"live_environment": "demo"}})
    with pytest.raises(KalshiError) as exc:
        seal.arm_from_desk(owner.root, _writer(), 500, 800, environment="production",
                           read_config=lambda: _read(owner.root))
    assert exc.value.status == 409 and "demo" in str(exc.value) and "production" in str(exc.value)
    assert _read(owner.root) == {"kalshi": {"live_environment": "demo"}}
    assert _seal_secrets(keychain) == {} and not owner.root.joinpath(*SEAL_PATH).exists()


def test_a_failed_seal_write_sets_config_back_off_and_says_so(owner, keychain, monkeypatch):
    write_config(owner.root, {})
    from agent import vault_keychain

    def unavailable(*_args, **_kwargs):
        raise vault_keychain.KeychainUnavailable("not reachable (test)")
    monkeypatch.setattr(vault_keychain, "store_key", unavailable)
    with pytest.raises(KalshiError) as exc:
        seal.arm_from_desk(owner.root, _writer(), 500, 800)
    assert exc.value.status == 503
    assert "kalshi.live_orders_enabled was set back off" in str(exc.value)
    assert _read(owner.root)["kalshi"]["live_orders_enabled"] is False
    assert not owner.root.joinpath(*SEAL_PATH).exists()


def test_a_raw_fault_in_one_revoke_never_skips_the_others_or_the_config_off(owner, keychain, monkeypatch):
    seal.seal_from_desk(owner.root, True, 500, 800, environment="demo")
    seal.arm_from_desk(owner.root, _writer(), 500, 800)
    real = seal._revoke

    def production_breaks(home, environment):
        if environment == "production":
            raise RuntimeError("keychain backend crashed (test)")
        return real(home, environment)
    monkeypatch.setattr(seal, "_revoke", production_breaks)
    with pytest.raises(KalshiError) as exc:
        seal.disarm_from_desk(owner.root, _writer())
    assert "RuntimeError" in str(exc.value) and "keychain backend crashed" not in str(exc.value)
    assert not owner.root.joinpath("kalshi_desk", "demo", "seal.json").exists()
    assert _read(owner.root)["kalshi"]["live_orders_enabled"] is False
