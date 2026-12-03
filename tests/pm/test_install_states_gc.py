"""Dependency state of a deleted checkout is reclaimed; state anything live could still read, or
whose checkout this process merely cannot see, is kept (``pm/install_states.py``)."""

from __future__ import annotations

import json
import os
import subprocess
import time

import pm.environments
import pytest
from hermes_cli.worktree_ops import _prune_stale_worktrees
from pm.filesystem import lock_fd, native
from pathlib import Path

import pm.install_states
from pm.environments import install_key
from pm.install_states import (
    collect_orphan_install_states,
    live_install_state_names,
    orphan_install_states,
    prune_install_states,
    retain_install_state_names,
)


def _state(installs, key, project_root):
    state = installs / key
    (state / "inputs").mkdir(parents=True)
    (state / "inputs" / ".project-root").write_text(str(project_root), encoding="utf-8")
    (state / "environments" / "gen" / "venv").mkdir(parents=True)
    return state


def test_startup_prune_reclaims_only_provably_deleted_checkouts(tmp_path, monkeypatch):
    installs = tmp_path / "home" / "installs"
    repo = tmp_path / "repo"
    (repo / ".worktrees").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    live_root = tmp_path / "home" / "hermes-agent"
    live_root.mkdir(parents=True)
    live = _state(installs, "aaaa", live_root)
    gone_scratch = _state(installs, "bbbb", tmp_path / "home" / "cache" / "scratch" / "clone")
    gone_worktree = _state(installs, "cccc", repo / ".worktrees" / "removed-by-hand")
    # Pre-record state (no .project-root) has no evidence either way: never touched.
    unknown = installs / "dddd"
    (unknown / "environments").mkdir(parents=True)
    # A data root shared across a mount boundary records checkouts this process cannot see:
    # a host install from inside a container, a container install from the host.
    host_install = _state(installs, "eeee", tmp_path / "other-host-home" / ".hermes" / "hermes-agent")
    container_install = _state(installs, "ffff", tmp_path / "opt-hermes")

    assert orphan_install_states(installs) == [gone_scratch, gone_worktree]
    monkeypatch.setattr(pm.environments, "installs_root", lambda: installs)
    # No tree under .worktrees/ is old enough to prune: the reclaim must still run.
    _prune_stale_worktrees(str(repo))
    assert not gone_scratch.exists() and not gone_worktree.exists()
    assert all(p.is_dir() for p in (live, unknown, host_install, container_install))


def test_held_orphan_is_kept(tmp_path):
    installs = tmp_path / "installs"
    locked = _state(installs, "dddd", tmp_path / "gone-a")
    leased = _state(installs, "eeee", tmp_path / "gone-b")
    runtime = _state(installs, "ffff", tmp_path / "gone-c")

    fds = [os.open(locked / ".install.lock", os.O_CREAT | os.O_RDWR, 0o600)]
    for lease_dir in (leased / "environments" / "gen" / ".leases",
                      runtime / "pm-runtime" / "generations" / "gen" / ".leases"):
        lease_dir.mkdir(parents=True)
        fds.append(os.open(lease_dir / "reader", os.O_CREAT | os.O_RDWR, 0o600))
    assert all(lock_fd(fd, wait=False) for fd in fds)
    try:
        assert collect_orphan_install_states(installs) == []
        assert locked.is_dir() and leased.is_dir() and runtime.is_dir()
    finally:
        for fd in fds:
            os.close(fd)
    # Locks released (owner exited): all are reclaimed on the next pass.
    assert sorted(p.name for p in collect_orphan_install_states(installs)) == ["dddd", "eeee", "ffff"]


@pytest.mark.platforms("posix")
@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root ignores directory modes")
def test_partly_removed_orphan_keeps_its_record_until_retried(tmp_path):
    installs = tmp_path / "installs"
    state = _state(installs, "aaaa", tmp_path / "gone")
    stuck = state / "environments" / "gen" / "venv"
    (stuck / "pyvenv.cfg").write_text("", encoding="utf-8")
    stuck.chmod(0o500)  # its entries cannot be unlinked: the removal stops part-way
    try:
        assert collect_orphan_install_states(installs) == []
        assert orphan_install_states(installs) == [state]
    finally:
        stuck.chmod(0o700)
    assert collect_orphan_install_states(installs) == [state] and not state.exists()


def test_retention_keeps_live_and_newest_only(tmp_path, monkeypatch):
    """After prune, live install survives even when older than others; only newest other kept."""
    import time

    home = tmp_path / "home"
    installs = home / "installs"
    live_root = home / "hermes-agent"
    live_root.mkdir(parents=True)
    (live_root / "hermes_cli").mkdir()
    # Live install is intentionally oldest so retention must protect it by identity, not mtime.
    live = _state(installs, "livekey00000001", live_root)
    old = _state(installs, "oldkey000000002", tmp_path / "wt-old")
    mid = _state(installs, "midkey000000003", tmp_path / "wt-mid")
    new = _state(installs, "newkey000000004", tmp_path / "wt-new")
    base = time.time() - 400
    for state, offset in ((live, 0), (old, 100), (mid, 200), (new, 300)):
        _utime(state, (base + offset, base + offset))

    keep = retain_install_state_names(installs, keep_newest=1, live_names={"livekey00000001"})
    assert keep == {"livekey00000001", "newkey000000004"}

    # live_install_state_names uses install_key(live_root); pin it to our live key.
    monkeypatch.setattr(
        pm.environments,
        "install_key",
        lambda root: "livekey00000001" if Path(root).resolve() == live_root.resolve() else "x",
    )
    removed = prune_install_states(installs, keep_newest=1)
    assert live.is_dir(), "prune must never delete the live install"
    assert new.is_dir(), "newest non-live must be kept"
    assert not old.exists() and not mid.exists()
    assert sorted(p.name for p in removed) == ["midkey000000003", "oldkey000000002"]


def test_retention_never_deletes_held_non_live(tmp_path, monkeypatch):
    installs = tmp_path / "home" / "installs"
    live = _state(installs, "livekey00000001", tmp_path / "home" / "hermes-agent")
    (tmp_path / "home" / "hermes-agent" / "hermes_cli").mkdir(parents=True, exist_ok=True)
    held = _state(installs, "heldkey00000002", tmp_path / "held-checkout")
    spare = _state(installs, "sparekey0000003", tmp_path / "spare-checkout")
    monkeypatch.setattr(pm.install_states, "live_install_state_names", lambda installs: {"livekey00000001"})
    fd = os.open(held / ".install.lock", os.O_CREAT | os.O_RDWR, 0o600)
    assert lock_fd(fd, wait=False)
    try:
        removed = prune_install_states(installs, keep_newest=0)
        assert live.is_dir() and held.is_dir()
        assert not spare.exists()
        assert [p.name for p in removed] == ["sparekey0000003"]
    finally:
        os.close(fd)


def test_retention_fail_closed_when_live_unknown(tmp_path, monkeypatch):
    """Empty live detection must not mtime-prune; all non-orphan dirs survive (AC3)."""
    import time

    home = tmp_path / "home"
    installs = home / "installs"
    # No gateway.lock, no home/hermes-agent — live_install_state_names would be empty.
    # Checkouts still exist so they are not orphans.
    a = _state(installs, "aaaold000000001", tmp_path / "checkout-a")
    b = _state(installs, "bbbmid000000002", tmp_path / "checkout-b")
    c = _state(installs, "cccnew000000003", tmp_path / "checkout-c")
    base = time.time() - 300
    for state, offset in ((a, 0), (b, 100), (c, 200)):
        _utime(state, (base + offset, base + offset))

    monkeypatch.setattr(pm.install_states, "live_install_state_names", lambda installs: set())
    keep = retain_install_state_names(installs, keep_newest=1, live_names=set())
    assert keep == {"aaaold000000001", "bbbmid000000002", "cccnew000000003"}

    removed = prune_install_states(installs, keep_newest=1)
    assert a.is_dir() and b.is_dir() and c.is_dir(), "fail-closed: non-orphans must all survive empty live"
    assert removed == []


def test_retention_protects_worktree_when_lock_argv_is_main_py(tmp_path, monkeypatch):
    """Published launcher argv[0] is hermes_cli/main.py; sibling alone must not drop the worktree.

    gateway/status._record_argv rewrites ``-c`` to ``…/hermes_cli/main.py``. Taking only that
    path's parent looks for hermes_cli/hermes_cli and misses the running checkout. A different
    sibling hermes-agent still makes live non-empty, so prune would delete the worktree state.
    """
    home = tmp_path / "home"
    installs = home / "installs"
    running = home / "wt" / "gateway-checkout"
    (running / "hermes_cli").mkdir(parents=True)
    main_py = running / "hermes_cli" / "main.py"
    main_py.write_text("# entry\n", encoding="utf-8")
    sibling = home / "hermes-agent"
    (sibling / "hermes_cli").mkdir(parents=True)

    run_key = install_key(running)
    sib_key = install_key(sibling)
    assert run_key != sib_key
    run_state = _state(installs, run_key, running)
    sib_state = _state(installs, sib_key, sibling)
    old_state = _state(installs, "oldkey0000000003", tmp_path / "wt-old")
    base = time.time() - 300
    for state, offset in ((run_state, 0), (sib_state, 100), (old_state, 200)):
        _utime(state, (base + offset, base + offset))

    (home / "gateway.lock").write_text(
        json.dumps({"pid": 1, "argv": [str(main_py), "gateway", "run"]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "gateway.status.is_gateway_runtime_lock_active",
        lambda path=None: True,
    )

    names = live_install_state_names(installs)
    assert run_key in names, "walk-up from hermes_cli/main.py must find the checkout root"
    assert sib_key in names

    removed = prune_install_states(installs, keep_newest=0)
    assert run_state.is_dir(), "running worktree state must survive prune"
    assert sib_state.is_dir()
    assert not old_state.exists()
    assert sorted(p.name for p in removed) == ["oldkey0000000003"]


def test_retention_ignores_lock_argv_when_lock_not_held(tmp_path, monkeypatch):
    """A lock file on disk with no holder must not shape the live set from its argv."""
    home = tmp_path / "home"
    installs = home / "installs"
    running = home / "wt" / "stale-checkout"
    (running / "hermes_cli").mkdir(parents=True)
    main_py = running / "hermes_cli" / "main.py"
    main_py.write_text("# entry\n", encoding="utf-8")
    sibling = home / "hermes-agent"
    (sibling / "hermes_cli").mkdir(parents=True)

    run_key = install_key(running)
    sib_key = install_key(sibling)
    _state(installs, run_key, running)
    _state(installs, sib_key, sibling)

    (home / "gateway.lock").write_text(
        json.dumps({"pid": 1, "argv": [str(main_py), "gateway", "run"]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "gateway.status.is_gateway_runtime_lock_active",
        lambda path=None: False,
    )

    names = live_install_state_names(installs)
    assert run_key not in names
    assert names == {sib_key}

def _utime(path, times):
    """Stamp atime/mtime. Prefer not following links where the platform allows it (posix);
    CPython on Windows raises NotImplementedError for ``follow_symlinks=False`` on utime."""
    if os.utime in os.supports_follow_symlinks:
        os.utime(path, times, follow_symlinks=False)
    else:
        os.utime(path, times)


def _age(state, days):
    then = time.time() - days * 86400
    for path in sorted(state.rglob("*"), reverse=True) + [state]:
        _utime(path, (then, then))

def test_unprovable_missing_checkout_is_reclaimed_once_unused_past_retention(tmp_path):
    installs = tmp_path / "home" / "installs"
    present_root = tmp_path / "review" / "present"
    present_root.mkdir(parents=True)
    fresh = _state(installs, "aaaa", tmp_path / "review" / "fresh")
    idle = _state(installs, "bbbb", tmp_path / "review" / "idle")
    leased = _state(installs, "cccc", tmp_path / "review" / "leased")
    present = _state(installs, "dddd", present_root)
    lease_dir = leased / "environments" / "gen" / ".leases"
    lease_dir.mkdir()
    fd = os.open(lease_dir / "reader", os.O_CREAT | os.O_RDWR, 0o600)
    assert lock_fd(fd, wait=False)
    for state in (idle, leased, present):
        _age(state, 30)
    try:
        assert collect_orphan_install_states(installs) == [idle]
    finally:
        os.close(fd)
    assert all(p.is_dir() for p in (fresh, leased, present)) and not idle.exists()


@pytest.mark.parametrize(("days", "reclaimed"), [(0, False), (1, True), (None, False)])
def test_retention_days_from_config_yaml_decides_reclaim(tmp_path, days, reclaimed):
    """0 keeps an unprovable state forever; a custom value moves the cutoff (2 days idle: kept
    under the 14-day default, reclaimed under 1)."""
    if days is not None:
        (tmp_path / "home").mkdir()
        (tmp_path / "home" / "config.yaml").write_text(
            f"worktrees:\n  install_state_retention_days: {days}\n", encoding="utf-8")
    installs = tmp_path / "home" / "installs"
    state = _state(installs, "aaaa", tmp_path / "review" / "gone")
    _age(state, 2)
    assert (collect_orphan_install_states(installs) == [state]) is reclaimed
    assert state.exists() is not reclaimed


@pytest.mark.parametrize(("root_days", "profile_days", "reclaimed"), [(0, None, False), (None, 0, True)])
def test_retention_comes_from_the_store_owner_not_the_active_profile(tmp_path, root_days, profile_days, reclaimed):
    """Every profile of a root shares ``<root>/installs``: the root's setting decides for all of
    them, whichever profile runs the collection."""
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    root = tmp_path / ".hermes"
    named = root / "profiles" / "work"
    named.mkdir(parents=True)
    for home, days in ((root, root_days), (named, profile_days)):
        if days is not None:
            (home / "config.yaml").write_text(
                f"worktrees:\n  install_state_retention_days: {days}\n", encoding="utf-8")
    token = set_hermes_home_override(named)
    try:
        installs = pm.environments.installs_root()
        assert installs == root / "installs"
        state = _state(installs, "aaaa", tmp_path / "unmounted" / "checkout")
        _age(state, 30)
        assert (collect_orphan_install_states(installs) == [state]) is reclaimed
    finally:
        reset_hermes_home_override(token)
    assert state.exists() is not reclaimed


def test_symlinked_installs_reads_retention_from_the_home_not_the_link_target(tmp_path):
    """``installs/`` moved to another disk via a symlink: the opt-out in the home's config still
    applies, and the link target's parent is not turned into a Hermes home."""
    root = tmp_path / "home"
    root.mkdir()
    (root / "config.yaml").write_text("worktrees:\n  install_state_retention_days: 0\n", encoding="utf-8")
    target = tmp_path / "bigdisk" / "installs"
    target.mkdir(parents=True)
    (root / "installs").symlink_to(target, target_is_directory=True)
    state = _state(root / "installs", "aaaa", tmp_path / "unmounted" / "checkout")
    _age(state, 30)
    assert collect_orphan_install_states(root / "installs") == []
    assert state.exists() and sorted(p.name for p in target.parent.iterdir()) == ["installs"]


def test_state_used_while_another_orphan_is_removed_is_kept(tmp_path, monkeypatch):
    """Candidates are listed before any removal starts; a state launched (lease taken and
    released) while an earlier, large orphan is still being removed is back in use."""
    import pm.install_states
    from hermes_cli.runtime_state import lease_directory

    installs = tmp_path / "home" / "installs"
    deleted = _state(installs, "aaaa", tmp_path / "home" / "cache" / "scratch" / "gone")
    used = _state(installs, "bbbb", tmp_path / "unmounted" / "checkout")
    (used / "environments" / "gen" / ".lease-managed").touch()
    _age(used, 30)
    rmtree = pm.install_states.shutil.rmtree

    def remove_then_launch(path, *args, **kwargs):
        # The removal spells paths with long_root() on Windows, so compare the native spelling.
        if Path(native(path)) == deleted / "environments":
            release = lease_directory(used / "environments" / "gen")
            release()
        return rmtree(path, *args, **kwargs)

    monkeypatch.setattr(pm.install_states.shutil, "rmtree", remove_then_launch)
    assert collect_orphan_install_states(installs) == [deleted]
    assert (used / "environments" / "gen" / "venv").is_dir()
