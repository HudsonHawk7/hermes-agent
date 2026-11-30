"""A 502 from a profile's plugin host names its cause (#0f46e1a3).

``forward_secondary_plugin_request`` answers fixed text whatever went wrong, so a log that keeps
only response bodies -- a sandbox run's ``desktop.log``, for one -- reads "could not run in this
profile's plugin host" and stops there. Sixteen attempts went into guessing behind that sentence.
The ``cause`` field says which failure it was without quoting the plugin's own exception.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from starlette.requests import Request

from hermes_cli import web_server_plugin_profiles as profiles
from hermes_cli.plugin_host_wire import PluginHostUnavailable

DETAIL = "plugin 'avatar-map' could not run in this profile's plugin host"


def _request() -> Request:
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    class _App:  # the token guard reads request.app.state.auth_required
        class state:
            auth_required = False

    return Request({"type": "http", "method": "POST",
                    "path": "/api/plugins/avatar-map/moves/render",
                    "headers": [], "query_string": b"", "app": _App()}, receive)


def _served(monkeypatch, exc: BaseException) -> None:
    monkeypatch.setattr(profiles, "_secondary_hosted_plugin",
                        lambda name: {"_dir": "d", "_api_file": "plugin_api.py"})
    monkeypatch.setattr(profiles, "secondary_profile_home", lambda: Path("home"))

    async def boom(home, name, call):
        raise exc

    monkeypatch.setattr(profiles, "run_hosted_request", boom)


def _answer(monkeypatch, exc: BaseException) -> tuple[int, dict]:
    _served(monkeypatch, exc)
    response = asyncio.run(profiles.forward_secondary_plugin_request(_request(), "avatar-map"))
    assert response is not None
    return response.status_code, json.loads(bytes(response.body))


def test_a_host_that_never_started_is_named_a_start_timeout(monkeypatch):
    status, body = _answer(monkeypatch, PluginHostUnavailable(
        "plugin host failed to start (python -P -m hermes_cli.plugin_host_child): TimeoutError()"))

    assert status == 502
    assert body == {"detail": DETAIL, "cause": "host-start-timeout"}


def test_a_host_that_died_mid_request_is_named_an_exit(monkeypatch):
    status, body = _answer(monkeypatch, PluginHostUnavailable(
        "the plugin host for this profile exited (code 1); Hermes restarts it and reloads its plugins"))

    assert status == 502
    assert body["cause"] == "host-exited"


def test_a_plugin_that_cannot_import_is_named_as_the_plugins_own(monkeypatch):
    status, body = _answer(monkeypatch, ModuleNotFoundError("No module named 'force_media_core'"))

    assert status == 502
    assert body["cause"] == "plugin-import-failed"


def test_any_other_plugin_failure_is_named_plainly(monkeypatch):
    status, body = _answer(monkeypatch, ValueError("the scene has no anchor"))

    assert status == 502
    assert body["cause"] == "plugin-error"
