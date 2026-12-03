"""The desk's key routes: write-only, owner's default home only, behind the dashboard's own route guard.

``plugin_api.py`` is loaded by path exactly the way Hermes mounts it (``spec_from_file_location``) and served
through FastAPI's TestClient. The guard is Hermes's real ``hermes_cli.web_server._require_token``; the keychain
is the in-memory stand-in from conftest.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

API_FILE = Path(__file__).resolve().parents[3] / "plugins" / "kalshi_desk" / "dashboard" / "plugin_api.py"
PREFIX = "/api/plugins/kalshi_desk"


@pytest.fixture
def api():
    for name in [n for n in sys.modules if n.startswith("hermes_plugins_kalshi_desk_api")]:
        sys.modules.pop(name)
    spec = importlib.util.spec_from_file_location("kalshi_desk_plugin_api_under_test", API_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router, prefix=PREFIX)
    return module, TestClient(app)


@pytest.fixture
def token_header():
    from hermes_cli import web_server
    return {web_server._SESSION_HEADER_NAME: web_server._SESSION_TOKEN}


def _no_secret(response, *secrets):
    text = response.text
    for secret in secrets:
        assert secret not in text


def test_without_the_dashboard_session_the_key_routes_answer_401_and_store_nothing(api, homes, keychain,
                                                                                  ed25519_pem, key_id):
    _module, client = api
    pem = ed25519_pem[1]
    for method, path, body in (("get", "/live/key", None), ("post", "/live/key", {"api_key_id": key_id, "private_key": pem}),
                               ("post", "/live/key/clear", {})):
        response = getattr(client, method)(PREFIX + path, **({"json": body} if body is not None else {}))
        assert response.status_code == 401, (path, response.text)
        _no_secret(response, key_id, pem)
    assert keychain.entries == {}


def test_save_is_write_only_and_reads_back_set_or_not_set(api, homes, keychain, ed25519_pem, key_id, token_header):
    _module, client = api
    pem = ed25519_pem[1]
    assert client.get(PREFIX + "/live/key", headers=token_header).json() == {"api_key_id": "not set",
                                                                             "private_key": "not set"}
    saved = client.post(PREFIX + "/live/key", json={"api_key_id": key_id, "private_key": pem}, headers=token_header)
    assert saved.status_code == 200, saved.text
    assert saved.json() == {"api_key_id": "set", "private_key": "set"}
    _no_secret(saved, key_id, pem.splitlines()[1])
    read = client.get(PREFIX + "/live/key", headers=token_header)
    assert read.json() == {"api_key_id": "set", "private_key": "set"}
    _no_secret(read, key_id, pem.splitlines()[1])
    assert len(keychain.entries) == 1
    cleared = client.post(PREFIX + "/live/key/clear", json={}, headers=token_header)
    assert cleared.json() == {"api_key_id": "not set", "private_key": "not set"}
    assert keychain.entries == {}


def test_a_bot_profile_desk_can_neither_save_nor_read_nor_clear(api, homes, keychain, ed25519_pem, key_id,
                                                                token_header, monkeypatch):
    root, bot = homes
    _module, client = api
    pem = ed25519_pem[1]
    client.post(PREFIX + "/live/key", json={"api_key_id": key_id, "private_key": pem}, headers=token_header)
    monkeypatch.setenv("HERMES_HOME", str(bot))  # the request is now served for the bot's profile
    for method, path, body in (("get", "/live/key", None), ("post", "/live/key", {"api_key_id": "x2", "private_key": pem}),
                               ("post", "/live/key/clear", {})):
        response = getattr(client, method)(PREFIX + path, headers=token_header,
                                           **({"json": body} if body is not None else {}))
        assert response.status_code == 403, (path, response.text)
        _no_secret(response, key_id, pem.splitlines()[1])
    assert len(keychain.entries) == 1  # the owner's key is untouched


@pytest.mark.parametrize("body", [
    {"api_key_id": "has spaces in it", "private_key": "x"},
    {"api_key_id": "good-id", "private_key": "-----BEGIN PRIVATE KEY-----\nAAAAleaked\n-----END PRIVATE KEY-----"},
    {"api_key_id": "good-id"},
    {"private_key": "x"},
    {"api_key_id": "good-id", "private_key": "x", "live_orders_enabled": True},
])
def test_a_bad_key_body_is_refused_without_echoing_it(api, homes, keychain, token_header, body):
    _module, client = api
    response = client.post(PREFIX + "/live/key", json=body, headers=token_header)
    assert response.status_code == 400, response.text
    _no_secret(response, "AAAAleaked", "has spaces in it")
    assert keychain.entries == {}


@pytest.mark.parametrize("raw", [b"-----BEGIN PRIVATE KEY-----AAAAleaked", b'"AAAAleaked"', b"[1,2]", b"x" * 40000],
                         ids=["bare-pem", "json-string", "json-list", "oversize"])
def test_a_body_that_is_not_a_json_object_is_refused_without_echoing_it(api, homes, keychain, token_header, raw):
    _module, client = api
    response = client.post(PREFIX + "/live/key", content=raw,
                           headers={**token_header, "Content-Type": "application/json"})
    assert response.status_code in (400, 413), response.text
    _no_secret(response, "AAAAleaked")
    assert keychain.entries == {}


@pytest.mark.parametrize("path", ["/paper", "/paper/setup", "/paper/close", "/opening/rule"])
def test_every_other_desk_route_still_refuses_key_fields(api, homes, token_header, path):
    _module, client = api
    response = client.post(PREFIX + path, json={"private_key": "AAAAleaked"}, headers=token_header)
    assert response.status_code == 400
    _no_secret(response, "AAAAleaked")


def test_the_owner_snapshot_shows_key_presence_and_a_bot_snapshot_does_not(api, homes, keychain, ed25519_pem,
                                                                           key_id, token_header, monkeypatch):
    module, client = api

    class FakePublic:
        def get_json(self, path, query=None):
            return {"markets": []}

        def spot(self):
            return {"source": "test", "amount": "1"}

    desk = module._part("desk")
    monkeypatch.setattr(desk, "PublicClient", FakePublic)
    root, bot = homes
    client.post(PREFIX + "/live/key", json={"api_key_id": key_id, "private_key": ed25519_pem[1]}, headers=token_header)
    owner_shot = client.get(PREFIX + "/snapshot", headers=token_header)
    assert owner_shot.status_code == 200, owner_shot.text
    assert owner_shot.json()["ticket"]["api_key_id"] == "set"
    _no_secret(owner_shot, key_id)
    monkeypatch.setenv("HERMES_HOME", str(bot))
    bot_shot = client.get(PREFIX + "/snapshot", headers=token_header)
    assert bot_shot.status_code == 200, bot_shot.text
    assert bot_shot.json()["ticket"]["api_key_id"] == desk.KEY_NOT_SHOWN
    _no_secret(bot_shot, key_id)
    assert "live/key" not in json.dumps(bot_shot.json())
