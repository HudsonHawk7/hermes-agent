"""``_is_process_home`` must answer for the disk on every call.

A remembered "this path is the process home" would be a cross-profile credential leak:
``owner_secret_scope`` hands the launch profile's env-only keys to whatever home this answers
True for. A link that is repointed, or a re-pin, has to flip the answer on the very next call
even though the same path string was asked about before.
"""

from __future__ import annotations

import pytest

import hermes_constants
from agent.secret_scope import _is_process_home


@pytest.fixture(autouse=True)
def _unpinned(monkeypatch):
    monkeypatch.setattr(hermes_constants, "_PINNED_PROCESS_HERMES_HOME", None)
    yield
    hermes_constants.pin_process_hermes_home(None)


@pytest.fixture
def homes(tmp_path, monkeypatch):
    launch = tmp_path / "launch"
    elsewhere = tmp_path / "elsewhere"
    launch.mkdir()
    elsewhere.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(launch))
    return launch, elsewhere


def _link(tmp_path, target):
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this platform or account cannot create symlinks")
    return link


def test_is_process_home_never_true_for_repointed_home(homes, tmp_path, monkeypatch):
    from tui_gateway.launch_profile_policy import owner_secret_scope

    launch, elsewhere = homes
    monkeypatch.setenv("LAUNCH_ENV_ONLY_KEY", "launch-value")
    hermes_constants.pin_process_hermes_home(launch)
    link = _link(tmp_path, launch)

    assert _is_process_home(link) is True
    # The launch profile's env-only key is what a wrong True would hand out.
    assert owner_secret_scope(link)["LAUNCH_ENV_ONLY_KEY"] == "launch-value"

    link.unlink()
    link.symlink_to(elsewhere, target_is_directory=True)

    assert _is_process_home(link) is False
    assert "LAUNCH_ENV_ONLY_KEY" not in owner_secret_scope(link)


def test_is_process_home_follows_repin_and_hermes_home_change(homes, monkeypatch):
    launch, served = homes
    assert _is_process_home(launch) is True

    hermes_constants.pin_process_hermes_home(served)
    assert _is_process_home(launch) is False
    assert _is_process_home(served) is True

    hermes_constants.pin_process_hermes_home(launch)
    assert _is_process_home(served) is False

    # A host that mirrors a served profile into HERMES_HOME does not move the launch identity.
    monkeypatch.setenv("HERMES_HOME", str(served))
    assert _is_process_home(launch) is True
    assert _is_process_home(served) is False


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
