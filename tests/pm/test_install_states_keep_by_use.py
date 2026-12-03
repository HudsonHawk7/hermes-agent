"""Environments used recently survive retention, inside a disk budget (``pm/install_states.py``).

Every worktree that boots Hermes keeps its own install state under ``<home>/installs/<key>``. Retention
kept the live install plus the newest ONE other state, so two bots testing in different worktrees
deleted each other's environment and nearly every run started with a multi-GB rebuild (12/3). A state
used inside ``worktrees.install_state_keep_hours`` is now kept however many there are, and the ones
kept stay inside ``worktrees.install_state_max_gb``: oldest-used evicted first. Live installs and Jump
slots are never counted or removed.

"Used" is ``<state>/last-used``, stamped by ``pm.environments.lease_directory`` on every launch. A
directory mtime is not usable for this on Windows (NTFS updates it lazily), which is why the lease-dir
signal alone already fails ``test_state_used_while_another_orphan_is_removed_is_kept`` on force/carry.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from pm.environments import install_key
from pm.install_states import prune_install_states

MIB = 1024 * 1024


def _checkout(path: Path) -> Path:
    """A checkout: ``hermes_cli`` is what marks a directory as an install root."""
    (path / "hermes_cli").mkdir(parents=True, exist_ok=True)
    (path / "hermes_cli" / "__init__.py").write_text("", encoding="utf-8")
    return path


def _utime(path: Path, when: float) -> None:
    """Stamp atime/mtime. Prefer not following links where the platform allows it (posix);
    CPython on Windows raises NotImplementedError for ``follow_symlinks=False`` on utime."""
    if os.utime in os.supports_follow_symlinks:
        os.utime(path, times=(when, when), follow_symlinks=False)
    else:
        os.utime(path, times=(when, when))


def _home(tmp_path: Path) -> Path:
    """A data root with a live install (the checkout retention must always protect)."""
    home = tmp_path / "home"
    (home / "installs").mkdir(parents=True)
    _checkout(home / "hermes-agent")
    return home


def _used(state: Path, hours_ago: float) -> None:
    """Leave the state as a launch *hours_ago* would: every clock it keeps, plus ``last-used``."""
    when = time.time() - hours_ago * 3600
    stamp = state / "last-used"
    stamp.touch(exist_ok=True)
    for path in [*state.rglob("*"), state]:
        _utime(path, when)


def _state(
    installs: Path,
    key: str,
    project_root: Path,
    *,
    used_hours_ago: float = 0.0,
    size_bytes: int = 0,
) -> Path:
    """One install state dir shaped like a real one, last used *used_hours_ago* hours ago."""
    state = installs / key
    (state / "inputs").mkdir(parents=True)
    (state / "inputs" / ".project-root").write_text(str(project_root), encoding="utf-8")
    (state / "environments" / "gen" / "venv").mkdir(parents=True)
    if size_bytes:
        (state / "environments" / "gen" / "payload.bin").write_bytes(b"\0" * size_bytes)
    _used(state, used_hours_ago)
    return state


def test_two_worktrees_in_three_rounds_rebuild_nothing(tmp_path):
    """The measured failure: A and B test in turn, so each run rebuilt the other's environment."""
    home = _home(tmp_path)
    installs = home / "installs"
    worktrees = [_checkout(tmp_path / "wt-a"), _checkout(tmp_path / "wt-b")]
    rebuilds = 0
    for round_index in range(3):
        for checkout in worktrees:
            state = installs / install_key(checkout)
            if not state.is_dir():
                if round_index:
                    rebuilds += 1  # the run paid for a full environment build again
                _state(installs, state.name, checkout)  # first install of this worktree
            _used(state, 0)  # this run just used it
            prune_install_states(installs)  # end-of-install retention, defaults
    assert rebuilds == 0, "a worktree used minutes ago must not rebuild its environment next run"
    assert all((installs / install_key(checkout)).is_dir() for checkout in worktrees)


def test_a_state_unused_past_the_window_goes_and_one_used_inside_it_stays(tmp_path):
    """The 24 h default window is the whole count policy: recent use, not a count of dirs."""
    home = _home(tmp_path)
    installs = home / "installs"
    recent_a = _state(installs, "recentkey0000001", _checkout(tmp_path / "wt-recent-a"), used_hours_ago=2)
    recent_b = _state(installs, "recentkey0000002", _checkout(tmp_path / "wt-recent-b"), used_hours_ago=1)
    stale = _state(installs, "stalekey00000002", _checkout(tmp_path / "wt-stale"), used_hours_ago=30)

    removed = prune_install_states(installs)

    assert recent_a.is_dir() and recent_b.is_dir(), "both are inside the default 24 h window"
    assert not stale.exists(), "unused for 30 h is outside it"
    assert [p.name for p in removed] == ["stalekey00000002"]


def test_over_the_disk_limit_the_oldest_used_goes_first(tmp_path):
    """Three 4 MiB states inside the window, a 10 MiB budget: only the oldest-used leaves."""
    home = _home(tmp_path)
    installs = home / "installs"
    _state(installs, "oldestkey000001", _checkout(tmp_path / "wt-oldest"),
           used_hours_ago=3, size_bytes=4 * MIB)
    middle = _state(installs, "middlekey000002", _checkout(tmp_path / "wt-middle"),
                    used_hours_ago=2, size_bytes=4 * MIB)
    newest = _state(installs, "newestkey000003", _checkout(tmp_path / "wt-newest"),
                    used_hours_ago=1, size_bytes=4 * MIB)

    removed = prune_install_states(installs, keep_hours=24, max_bytes=10 * MIB)

    assert [p.name for p in removed] == ["oldestkey000001"], "oldest-used is evicted first"
    assert middle.is_dir() and newest.is_dir(), "two 4 MiB states still fit the 10 MiB budget"


def test_live_installs_and_jump_slots_are_never_counted_or_removed(tmp_path):
    """A budget already blown by live installs and slots evicts the one other state, never them."""
    home = _home(tmp_path)
    installs = home / "installs"
    live = _state(installs, install_key(home / "hermes-agent"), home / "hermes-agent", size_bytes=4 * MIB)
    slot_a = _checkout(home / "slots" / "A")
    slot_b = _checkout(home / "slots" / "B")
    a = _state(installs, install_key(slot_a), slot_a, size_bytes=4 * MIB)
    b = _state(installs, install_key(slot_b), slot_b, size_bytes=4 * MIB)
    other = _state(installs, "otherkey0000001", _checkout(tmp_path / "wt-other"),
                   used_hours_ago=1, size_bytes=4 * MIB)

    removed = prune_install_states(installs, keep_hours=24, max_bytes=1 * MIB)

    assert live.is_dir(), "the live install is never a candidate"
    assert a.is_dir() and b.is_dir(), "a Jump slot's standby environment survives (PR 17)"
    assert not other.exists(), "the only evictable state pays for the budget on its own"
    assert [p.name for p in removed] == ["otherkey0000001"]


def test_every_removal_logs_its_name_size_and_reason(tmp_path, caplog):
    """No silent removal: the log names the state, its size and why it went."""
    home = _home(tmp_path)
    installs = home / "installs"
    stale = _state(installs, "stalekey00000002", _checkout(tmp_path / "wt-stale"),
                   used_hours_ago=40, size_bytes=2 * MIB)
    big = _state(installs, "bigkey000000003", _checkout(tmp_path / "wt-big"),
                 used_hours_ago=1, size_bytes=6 * MIB)

    with caplog.at_level(logging.INFO, logger="pm.install_states"):
        prune_install_states(installs, keep_hours=24, max_bytes=4 * MIB)

    assert not stale.exists() and not big.exists()
    text = caplog.text
    assert "stalekey00000002" in text and "unused" in text, "an aged state says why it went"
    assert "bigkey000000003" in text and "limit" in text, "a budget eviction says why it went"
    assert text.count("MB") >= 2, "each line carries the size reclaimed"


def test_a_launch_marks_the_install_state_used(tmp_path):
    """The stamp retention reads is written by the launch path, not by the tests alone."""
    from hermes_cli.runtime_state import lease_generation

    state = tmp_path / "installs" / "key000000000001"
    generation = state / "environments" / "gen"
    (generation / "venv").mkdir(parents=True)
    (generation / ".lease-managed").touch()

    release = lease_generation(generation / "venv")
    try:
        stamp = state / "last-used"
        assert stamp.is_file(), "every activation must leave the last-used stamp"
        assert time.time() - stamp.stat().st_mtime < 60, "and it must be stamped now"
    finally:
        release()


def test_the_window_and_the_budget_come_from_the_data_root_config(tmp_path):
    """Both settings are read from the root that owns ``installs/``, not hardcoded here."""
    home = _home(tmp_path)
    (home / "config.yaml").write_text(
        "worktrees:\n  install_state_keep_hours: 1\n  install_state_max_gb: 0\n", encoding="utf-8"
    )
    installs = home / "installs"
    fresh = _state(installs, "freshkey00000001", _checkout(tmp_path / "wt-fresh"), used_hours_ago=0.5)
    fresh_b = _state(installs, "freshkey00000002", _checkout(tmp_path / "wt-fresh-b"), used_hours_ago=0.75)
    old = _state(installs, "oldkey000000002", _checkout(tmp_path / "wt-old"), used_hours_ago=2)

    prune_install_states(installs)

    assert fresh.is_dir() and fresh_b.is_dir(), "both are inside the configured 1 h window"
    assert not old.exists(), "outside it: the 24 h default must not win over the setting"


def test_zero_keep_hours_keeps_nothing_by_use(tmp_path):
    """``install_state_keep_hours: 0`` is the honest off switch: live installs only."""
    home = _home(tmp_path)
    (home / "config.yaml").write_text(
        "worktrees:\n  install_state_keep_hours: 0\n", encoding="utf-8"
    )
    installs = home / "installs"
    just_used = _state(installs, "justused00000001", _checkout(tmp_path / "wt-just"), used_hours_ago=0)

    removed = prune_install_states(installs)

    assert not just_used.exists()
    assert [p.name for p in removed] == ["justused00000001"]
