"""The live-config guard names the test that rewrites a real ``config.yaml``.

Regression for 2026-11-29: a speaker-ID test resolved a live profile as its home and
replaced that profile's whole ``config.yaml`` (model, deny rules, trusted identities).
The home-I/O guard cannot see a write made by a child process, so the run stayed green.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.config_write_guard import (
    blame,
    changed_paths,
    live_config_paths,
    snapshot,
    unblamed_changes,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]

#: Env the nested run must not inherit from this one: they all declare where "home" is.
_INHERITED_HOME_ENV = (
    "HERMES_HOME",
    "HERMES_PROFILE",
    "HERMES_TEST_SANDBOX_HOME",
    "HERMES_TEST_ISOLATION",
    "HERMES_SCRATCH_DIR",
    "TMPDIR",
    "TMP",
    "TEMP",
)


def key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


@pytest.fixture
def live_root(tmp_path):
    """A disposable stand-in for the real home: one root config and one profile."""
    root = tmp_path / "hermes"
    (root / "profiles" / "alpha").mkdir(parents=True)
    (root / "config.yaml").write_text("model: real\n", encoding="utf-8")
    (root / "profiles" / "alpha" / "config.yaml").write_text("model: live\n", encoding="utf-8")
    return root


def test_the_guard_watches_the_root_config_and_every_profile(live_root):
    watched = {
        Path(os.path.relpath(path, live_root)).as_posix()
        for path in live_config_paths([live_root])
    }
    assert watched == {"config.yaml", "profiles/alpha/config.yaml"}


def test_a_rewritten_profile_config_is_reported(live_root):
    target = live_root / "profiles" / "alpha" / "config.yaml"
    before = snapshot([live_root])
    target.write_text("model: test-model\n", encoding="utf-8")
    assert changed_paths(before, snapshot([live_root])) == (key(target),)


def test_a_new_profile_config_counts_as_a_change(live_root):
    target = live_root / "profiles" / "beta" / "config.yaml"
    before = snapshot([live_root])
    target.parent.mkdir()
    target.write_text("model: test-model\n", encoding="utf-8")
    assert changed_paths(before, snapshot([live_root])) == (key(target),)


def test_a_deleted_config_counts_as_a_change(live_root):
    target = live_root / "profiles" / "alpha" / "config.yaml"
    before = snapshot([live_root])
    target.unlink()
    assert changed_paths(before, snapshot([live_root])) == (key(target),)


def test_touching_mtime_without_changing_the_text_is_not_a_rewrite(live_root):
    before = snapshot([live_root])
    os.utime(live_root / "config.yaml", (1_600_000_000, 1_600_000_000))
    assert changed_paths(before, snapshot([live_root])) == ()


def test_a_blamed_change_is_not_reported_again_at_session_end(live_root):
    before = snapshot([live_root])
    (live_root / "config.yaml").write_text("model: clobbered\n", encoding="utf-8")
    changed = changed_paths(before, snapshot([live_root]))
    assert changed == (key(live_root / "config.yaml"),)
    assert unblamed_changes([live_root], before) == changed
    blame("tests/example.py::test_bad_write", changed)
    assert unblamed_changes([live_root], before) == ()


def test_a_test_that_rewrites_a_live_config_fails_the_run_and_is_named(tmp_path):
    """The incident's shape: the write comes from a child process, so no guarded Python I/O."""
    home = tmp_path / "home"
    config = home / "profiles" / "live" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("model: real\ndeny:\n  - keep-this-rule\n", encoding="utf-8")
    child = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('model: test-model')"
    probe = tmp_path / "test_probe.py"
    probe.write_text(
        textwrap.dedent(
            f"""
            import subprocess
            import sys


            def test_a_quiet_test_changes_nothing():
                assert True


            def test_rewrites_the_live_profile_config_from_a_child():
                subprocess.run([sys.executable, "-c", {child!r}, {str(config)!r}], check=True)


            def test_a_quiet_test_after_the_culprit_changes_nothing():
                assert True
            """
        ),
        encoding="utf-8",
    )
    env = {name: value for name, value in os.environ.items() if name not in _INHERITED_HOME_ENV}
    env.update(
        HERMES_HOME=str(home),
        HOME=str(tmp_path / "account"),
        USERPROFILE=str(tmp_path / "account"),
        LOCALAPPDATA=str(tmp_path / "localappdata"),
        PYTHONPATH=str(PROJECT_ROOT),
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.conftest", "-p", "no:cacheprovider",
         "-q", str(probe)],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "a live Hermes config.yaml was rewritten during" in output
    # Only the culprit may be blamed. The blame message puts the nodeid on the same line
    # as "rewritten during", so an accusation against any other test shows up there too.
    accused_lines = [line for line in output.splitlines() if "rewritten during" in line]
    assert any("test_rewrites_the_live_profile_config_from_a_child" in line for line in accused_lines), output
    assert all(
        "test_a_quiet_test_after_the_culprit_changes_nothing" not in line
        for line in accused_lines
    ), output
