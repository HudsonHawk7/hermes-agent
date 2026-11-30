"""A plugin host child never runs the launch dependency sync (#0f46e1a3).

The host starts a child, waits for its ``hello`` within ``plugin_host._START_TIMEOUT_SECS`` (30 s),
and answers 502 "could not run in this profile's plugin host" to every request of that profile when
the hello never comes. ``prepare_launch`` was willing to begin a dependency sync in that child --
minutes of work for a profile whose home borrows the checkout and carries no install facts -- so a
sandbox run could lose the plugin, and the call button with it, with nothing naming the cause.
"""
from __future__ import annotations

import contextlib
import json
from pathlib import Path

import pytest

from hermes_cli import venv_sync

# Every lane: the owner check resolves the platform default root, so the marked-OS lanes must collect this file.
pytestmark = pytest.mark.platforms("any")


@pytest.fixture(autouse=True)
def _no_tool_downloads(monkeypatch):
    import pm.client

    monkeypatch.setattr(pm.client, "ensure_tools_for_sync", lambda: None)


def _checkout(tmp_path, monkeypatch) -> Path:
    """The ``install.sh`` layout: a default root that owns ``<root>/hermes-agent``."""
    import hermes_constants

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(hermes_constants, "_get_platform_default_hermes_home", lambda: tmp_path / ".hermes")
    for name in ("HERMES_DISABLE_LAZY_INSTALLS", "HERMES_E2E_SANDBOX",
                 "HERMES_PLUGIN_HOST_PROCESS", "HERMES_RUNTIME_DIR"):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / ".hermes" / "hermes-agent"
    root.mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "pyproject.toml").write_text("[project]\nname='example'\n", encoding="utf-8")
    (root / "install-stamp.json").write_text(
        json.dumps({"updateMechanism": "self", "commit": "abc"}), encoding="utf-8")
    return root


def test_a_plugin_host_child_never_starts_a_dependency_sync(tmp_path, monkeypatch):
    root = _checkout(tmp_path, monkeypatch)
    import pm

    monkeypatch.setattr(pm, "venv_is_current",
                        lambda **kw: pytest.fail("the plugin host child started a dependency sync"))
    monkeypatch.setenv("HERMES_PLUGIN_HOST_PROCESS", "1")

    assert venv_sync.prepare_launch(root, ["gateway", "run"]) is None


def test_a_gateway_launch_still_reaches_the_sync_without_the_marker(tmp_path, monkeypatch):
    """The negative control: the same checkout, launched as a gateway, does look at the environment."""
    root = _checkout(tmp_path, monkeypatch)
    import pm

    looked: list = []
    monkeypatch.setattr(pm, "venv_is_current", lambda **kw: looked.append(1) or True)

    # The fixture has no managed Python, so the launch stops deeper in; reaching that point is the point.
    with contextlib.suppress(RuntimeError):
        venv_sync.prepare_launch(root, ["gateway", "run"])

    assert looked, "a gateway launch must not skip the dependency check"
