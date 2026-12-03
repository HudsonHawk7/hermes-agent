"""Kalshi's demo environment beside production: a demo key and the live key are never mixed.

The demo host is Kalshi's own (openapi.yaml ``servers``: https://external-api.demo.kalshi.co/trade-api/v2).
``kalshi.live_environment`` picks it (NULL is production). Each environment keeps its own folder under the
owner's home: key, keychain pointer, seal, journal and confirms. Every request goes to a fake transport.
"""
from __future__ import annotations

import shutil

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from plugins.kalshi_desk import keystore, live, seal, settings
from plugins.kalshi_desk.errors import KalshiError
from tests.plugins.kalshi_desk.test_kalshi_connector import LIVE_ON, T0, TICKER, FakeTransport, created, write_config

DEMO_ON = {"kalshi": {**LIVE_ON["kalshi"], "live_environment": "demo"}}


def _pem():
    return ed25519.Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode("ascii")


def _writer():
    from hermes_cli.config import set_config_value
    return set_config_value


@pytest.fixture
def owner(homes, keychain):
    root, _bot = homes

    def connector(environment, *answers):
        transport = FakeTransport(*answers)
        return live.Connector(transport=transport, now=lambda: T0, environment=environment), transport
    connector.root = root
    return connector


def _order(conn, cid="cid-1", price=10, count=1):
    return conn.create_order(client_order_id=cid, ticker=TICKER, side="yes", price_cents=price, count=count)


def test_the_setting_is_production_when_null_and_refuses_anything_but_the_two_hosts():
    assert settings.live_environment({}) == "production"
    assert settings.live_environment({"kalshi": {"live_environment": " Demo "}}) == "demo"
    for bad in ("staging", "prod", True, 1):
        with pytest.raises(ValueError) as exc:
            settings.live_environment({"kalshi": {"live_environment": bad}})
        assert "kalshi.live_environment" in str(exc.value)
    assert set(settings.ENVIRONMENTS) == set(live.ENVIRONMENTS) == set(keystore.SUBDIRS)
    assert live.ENVIRONMENTS["demo"] == "https://external-api.demo.kalshi.co/trade-api/v2"


def test_a_demo_key_is_its_own_and_the_production_store_never_sees_it(owner, key_id):
    keystore.KeyStore(owner.root, "demo").save(key_id, _pem())
    assert keystore.KeyStore(owner.root, "demo").presence()["private_key"] == "set"
    assert keystore.KeyStore(owner.root).presence()["private_key"] == "not set"
    assert (owner.root / "kalshi_desk" / "demo" / "credentials.json").exists()
    assert not (owner.root / "kalshi_desk" / "live" / "credentials.json").exists()
    with pytest.raises(KalshiError) as exc:
        seal.arm_from_desk(owner.root, _writer(), 500, 800, environment="production")
    assert exc.value.status == 409 and "production key" in str(exc.value)


def test_a_demo_key_file_copied_into_the_production_folder_does_not_open(owner, key_id):
    keystore.KeyStore(owner.root, "demo").save(key_id, _pem())
    production = owner.root / "kalshi_desk" / "live"
    production.mkdir(parents=True, exist_ok=True)
    shutil.copy(owner.root / "kalshi_desk" / "demo" / "credentials.json", production / "credentials.json")
    with pytest.raises(KalshiError) as exc:
        keystore.KeyStore(owner.root).credentials()
    assert exc.value.status == 409 and "another folder" in str(exc.value)


def test_an_armed_demo_desk_sends_to_the_demo_host_only(owner, key_id):
    keystore.KeyStore(owner.root, "demo").save(key_id, _pem())
    write_config(owner.root, {"kalshi": {"live_environment": "demo"}})
    seal.arm_from_desk(owner.root, _writer(), 500, 800, environment="demo")
    conn, transport = owner("demo", created())
    assert _order(conn)["state"] == "accepted"
    (post,) = transport.posts()
    assert post["url"].startswith("https://external-api.demo.kalshi.co/trade-api/v2/")
    assert (owner.root / "kalshi_desk" / "demo" / "orders.jsonl").exists()
    assert not (owner.root / "kalshi_desk" / "live" / "orders.jsonl").exists()


def test_a_demo_seal_never_arms_production(owner, key_id, ed25519_pem):
    keystore.KeyStore(owner.root, "demo").save(key_id, _pem())
    keystore.KeyStore(owner.root).save(key_id, ed25519_pem[1])
    write_config(owner.root, {"kalshi": {"live_environment": "demo"}})
    seal.arm_from_desk(owner.root, _writer(), 500, 800, environment="demo")
    write_config(owner.root, LIVE_ON)  # config flipped to production by hand, same switch and caps
    conn, transport = owner("production")
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status == 403 and "Live orders are OFF" in str(exc.value)
    assert transport.calls == []
    # the read that saw production also revoked the demo seal: flipping config back does not re-arm demo
    seal.settle(owner.root, lambda: LIVE_ON, environment="demo")
    write_config(owner.root, DEMO_ON)
    demo, demo_transport = owner("demo")
    with pytest.raises(KalshiError):
        _order(demo)
    assert demo_transport.calls == []


def test_a_connector_opened_for_production_stops_when_config_says_demo(owner, key_id, ed25519_pem):
    keystore.KeyStore(owner.root).save(key_id, ed25519_pem[1])
    write_config(owner.root, LIVE_ON)
    seal.seal_from_desk(owner.root, True, 500, 800)
    conn, transport = owner("production")
    write_config(owner.root, DEMO_ON)
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status in (403, 409) and "Nothing was sent" in str(exc.value)
    assert transport.calls == []


def test_an_unknown_environment_in_config_sends_nothing(owner, key_id, ed25519_pem):
    keystore.KeyStore(owner.root).save(key_id, ed25519_pem[1])
    write_config(owner.root, LIVE_ON)
    seal.seal_from_desk(owner.root, True, 500, 800)
    conn, transport = owner("production")
    write_config(owner.root, {"kalshi": {**LIVE_ON["kalshi"], "live_environment": "staging"}})
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert exc.value.status in (400, 403)
    assert transport.calls == []


def test_demo_dollars_never_count_against_the_production_daily_cap(owner, key_id, ed25519_pem):
    keystore.KeyStore(owner.root, "demo").save(key_id, _pem())
    keystore.KeyStore(owner.root).save(key_id, ed25519_pem[1])
    write_config(owner.root, DEMO_ON)
    seal.seal_from_desk(owner.root, True, 500, 800, environment="demo")
    demo, _ = owner("demo", created(), created(order_id="ord-2"))
    _order(demo, "demo-1", price=99, count=4)  # $3.96 + fee
    _order(demo, "demo-2", price=99, count=4)
    write_config(owner.root, LIVE_ON)
    seal.seal_from_desk(owner.root, True, 500, 800)
    production, transport = owner("production", created())
    assert production.spent_today_cents() == 0
    assert _order(production, "prod-1", price=99, count=4)["state"] == "accepted"
    assert len(transport.posts()) == 1


def test_the_desks_off_revokes_both_environments(owner, keychain, key_id, ed25519_pem):
    keystore.KeyStore(owner.root, "demo").save(key_id, _pem())
    keystore.KeyStore(owner.root).save(key_id, ed25519_pem[1])
    seal.seal_from_desk(owner.root, True, 500, 800, environment="demo")
    seal.seal_from_desk(owner.root, True, 500, 800)
    assert len([1 for (service, _a) in keychain.entries if service == seal.SERVICE]) == 2
    seal.disarm_from_desk(owner.root, _writer())
    assert [1 for (service, _a) in keychain.entries if service == seal.SERVICE] == []
    assert not (owner.root / "kalshi_desk" / "demo" / "seal.json").exists()
    assert not (owner.root / "kalshi_desk" / "live" / "seal.json").exists()


def test_a_seal_file_the_os_will_not_read_right_now_is_not_revoked_on_a_guess(owner, key_id, ed25519_pem,
                                                                               monkeypatch):
    keystore.KeyStore(owner.root).save(key_id, ed25519_pem[1])
    write_config(owner.root, LIVE_ON)
    seal.seal_from_desk(owner.root, True, 500, 800)
    path = owner.root / "kalshi_desk" / "live" / "seal.json"
    real = type(path).read_text

    def locked(self, *args, **kwargs):
        if self.name == "seal.json":
            raise PermissionError("held by a scanner (test)")
        return real(self, *args, **kwargs)
    monkeypatch.setattr(type(path), "read_text", locked)
    conn, transport = owner("production")
    with pytest.raises(KalshiError) as exc:
        _order(conn)
    assert "could not be read just now" in str(exc.value)
    assert transport.calls == []
    monkeypatch.setattr(type(path), "read_text", real)
    assert path.exists()  # nothing was revoked: once the file reads again the armed desk sends
    again, _transport = owner("production", created())
    assert _order(again)["state"] == "accepted"
