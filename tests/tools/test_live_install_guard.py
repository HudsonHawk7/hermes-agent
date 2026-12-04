"""A worker cannot change the live HermesForce install. The install owner can.

RED on the base: the approval floor does not refuse a worker stop of the
desktop process, and yolo would let it through. The branch wires the floor.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from tools.approval import check_all_command_guards

WORKER = "architect"
OWNER = "Architect_ClaudeCode"
STOP = "taskkill /IM Hermes.exe /F"
GATEWAY_RESTART = "hermes gateway restart"
GATEWAY_STOP = "hermes gateway stop"
REFUSAL_MARK = "file a card for Architect_ClaudeCode to land it"


def _profile(monkeypatch, name: str) -> None:
    monkeypatch.setenv("HERMES_PROFILE", name)
    monkeypatch.delenv("HERMES_PROFILE_NAME", raising=False)


def _root(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "hermes"
    (root / "hermes-agent" / "apps" / "desktop" / "release").mkdir(parents=True)
    (root / "plugins").mkdir()
    (root / "desktop-plugins").mkdir()
    return root


def _assert_refused(blocked: dict | None) -> None:
    assert blocked is not None
    assert blocked["approved"] is False
    assert "hermesforce-build-protocol" in blocked["message"]
    assert REFUSAL_MARK in blocked["message"]


def test_worker_stop_of_hermes_exe_is_refused(monkeypatch):
    _profile(monkeypatch, WORKER)
    from tools.approval import _floor_block

    blocked = _floor_block(STOP)
    _assert_refused(blocked)


def test_yolo_does_not_bypass_a_worker_stop(monkeypatch):
    _profile(monkeypatch, WORKER)
    monkeypatch.setattr("tools.approval._yolo_active", lambda: True)
    _assert_refused(check_all_command_guards(STOP, "local"))


def test_container_skip_still_refuses_a_worker_stop(monkeypatch):
    _profile(monkeypatch, WORKER)
    _assert_refused(check_all_command_guards(STOP, "docker"))


def test_install_owner_is_not_refused(monkeypatch):
    _profile(monkeypatch, OWNER)
    from tools.live_install_guard import live_install_block

    assert live_install_block(STOP, profile=OWNER, owner=OWNER) is None


def test_worker_gateway_restart_is_refused(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    _root(tmp_path, monkeypatch)
    from tools.live_install_guard import live_install_block

    _assert_refused(live_install_block(GATEWAY_RESTART, profile=WORKER, owner=OWNER))


def test_worker_gateway_stop_is_refused(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    _root(tmp_path, monkeypatch)
    from tools.live_install_guard import live_install_block

    _assert_refused(live_install_block(GATEWAY_STOP, profile=WORKER, owner=OWNER))


def test_worker_npm_ci_in_the_live_root_is_refused(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    root = _root(tmp_path, monkeypatch)
    install = root / "hermes-agent"
    from tools.live_install_guard import live_install_block

    blocked = live_install_block(
        "npm ci",
        cwd=str(install),
        profile=WORKER,
        owner=OWNER,
        hermes_root=root,
    )
    _assert_refused(blocked)


def test_worker_npm_ci_in_a_worktree_is_allowed(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    root = _root(tmp_path, monkeypatch)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    from tools.live_install_guard import live_install_block

    assert live_install_block(
        "npm ci",
        cwd=str(worktree),
        profile=WORKER,
        owner=OWNER,
        hermes_root=root,
    ) is None


def test_worker_npm_prefix_pointing_at_the_live_root_is_refused(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    root = _root(tmp_path, monkeypatch)
    install = root / "hermes-agent"
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    from tools.live_install_guard import live_install_block

    blocked = live_install_block(
        "npm --prefix " + str(install) + " ci",
        cwd=str(worktree),
        profile=WORKER,
        owner=OWNER,
        hermes_root=root,
    )
    _assert_refused(blocked)


def test_worker_move_under_release_is_refused(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    root = _root(tmp_path, monkeypatch)
    release = root / "hermes-agent" / "apps" / "desktop" / "release"
    unpacked = release / "win-unpacked"
    unpacked.mkdir()
    from tools.live_install_guard import live_install_block

    blocked = live_install_block(
        "mv " + str(unpacked) + " " + str(release / "win-unpacked.bak"),
        cwd=str(tmp_path),
        profile=WORKER,
        owner=OWNER,
        hermes_root=root,
    )
    _assert_refused(blocked)


def test_worker_write_under_plugins_is_refused(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    root = _root(tmp_path, monkeypatch)
    target = root / "plugins" / "video-call" / "plugin.json"
    from tools.live_install_guard import write_path_block_message

    message = write_path_block_message(
        str(target), profile=WORKER, owner=OWNER, hermes_root=root,
    )
    assert message is not None
    assert "hermesforce-build-protocol" in message
    assert REFUSAL_MARK in message


def test_owner_write_under_plugins_is_not_refused(monkeypatch, tmp_path):
    _profile(monkeypatch, OWNER)
    root = _root(tmp_path, monkeypatch)
    target = root / "plugins" / "video-call" / "plugin.json"
    from tools.live_install_guard import write_path_block_message

    assert write_path_block_message(
        str(target), profile=OWNER, owner=OWNER, hermes_root=root,
    ) is None


def test_worker_read_of_the_live_tree_is_allowed(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    root = _root(tmp_path, monkeypatch)
    install = root / "hermes-agent"
    from tools.live_install_guard import live_install_block

    assert live_install_block(
        "rg live " + str(install),
        cwd=str(tmp_path),
        profile=WORKER,
        owner=OWNER,
        hermes_root=root,
    ) is None


def test_powershell_wrapper_does_not_hide_a_worker_stop(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    _root(tmp_path, monkeypatch)
    from tools.live_install_guard import live_install_block

    blocked = live_install_block(
        "powershell -Command " + STOP,
        profile=WORKER,
        owner=OWNER,
    )
    _assert_refused(blocked)


def test_default_owner_is_the_install_owner_when_the_setting_is_absent():
    from tools.live_install_guard import INSTALL_OWNER_DEFAULT, install_owner_name

    assert install_owner_name({}) == INSTALL_OWNER_DEFAULT
    assert install_owner_name({"hermesforce": {"install_owner": None}}) == ""


def test_install_owner_setting_round_trips_through_ruamel(tmp_path, monkeypatch):
    """The settings snippet Architect applies must be YAML ruamel accepts."""
    from ruamel.yaml import YAML

    snippet = "hermesforce:\n  install_owner: Architect_ClaudeCode\n"
    loaded = YAML(typ="safe").load(snippet)
    assert loaded["hermesforce"]["install_owner"] == "Architect_ClaudeCode"

    home = tmp_path / "home"
    home.mkdir()
    config_path = home / "config.yaml"
    config_path.write_text(snippet, encoding="utf-8")
    round_tripped = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert round_tripped == loaded

    monkeypatch.setenv("HERMES_HOME", str(home))
    from hermes_cli.config import load_config
    from tools.live_install_guard import install_owner_name

    assert install_owner_name(load_config()) == "Architect_ClaudeCode"


# --- the call's own directory, not the process cwd (t_2b71041e) --------------------------------
#
# A gateway/cron process runs with the live install as its cwd, so a floor that
# falls back to os.getcwd() refuses every git write, even in a throwaway
# worktree. The floor must judge the directory the command runs in.

GIT_WRITE = "git commit -m guard-cwd"


def _fake_hermes_root(tmp_path: Path, monkeypatch) -> Path:
    """Hermetic root: the floor resolves the live tree from here, not the real install."""
    root = _root(tmp_path, monkeypatch)
    monkeypatch.setattr("tools.live_install_guard._hermes_root", lambda: root)
    return root


def _worktree(tmp_path: Path) -> Path:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    return worktree


def _sitting_in_install(monkeypatch, root: Path) -> None:
    """What a gateway/cron process looks like: the live install is its cwd."""
    monkeypatch.setattr(os, "getcwd", lambda: str(root / "hermes-agent"))


def _unattended(monkeypatch) -> None:
    """No CLI/gateway/ask human is present; the gate resolves from policy."""
    monkeypatch.setattr("tools.approval._presence", lambda callback=None: (callback, False, False, False))


def test_worker_git_commit_in_a_worktree_is_allowed(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    _unattended(monkeypatch)
    _fake_hermes_root(tmp_path, monkeypatch)
    worktree = _worktree(tmp_path)
    from tools.approval import _floor_block

    assert _floor_block(GIT_WRITE, cwd=str(worktree)) is None
    assert check_all_command_guards(GIT_WRITE, "local", cwd=str(worktree))["approved"] is True


def test_worker_git_commit_in_the_live_install_is_refused(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    _unattended(monkeypatch)
    root = _fake_hermes_root(tmp_path, monkeypatch)

    _assert_refused(
        check_all_command_guards(GIT_WRITE, "local", cwd=str(root / "hermes-agent"))
    )


def test_process_cwd_is_never_consulted_when_the_tool_supplied_a_workdir(monkeypatch, tmp_path):
    _profile(monkeypatch, WORKER)
    _unattended(monkeypatch)
    root = _fake_hermes_root(tmp_path, monkeypatch)
    worktree = _worktree(tmp_path)
    _sitting_in_install(monkeypatch, root)
    from tools.approval import _floor_block

    assert _floor_block(GIT_WRITE, cwd=str(worktree)) is None
    assert check_all_command_guards(GIT_WRITE, "local", cwd=str(worktree))["approved"] is True
    _assert_refused(_floor_block(GIT_WRITE, cwd=str(root / "hermes-agent")))


def test_no_cwd_still_falls_back_to_the_process_cwd(monkeypatch, tmp_path):
    """The protection stays unconditional when the caller has no directory to offer."""
    _profile(monkeypatch, WORKER)
    root = _fake_hermes_root(tmp_path, monkeypatch)
    _sitting_in_install(monkeypatch, root)
    from tools.approval import _floor_block

    _assert_refused(_floor_block(GIT_WRITE))


def test_terminal_guard_passes_the_call_directory_to_the_floor(monkeypatch, tmp_path):
    """terminal_tool -> _run_approval_guards -> check_all_command_guards(cwd=...)."""
    _profile(monkeypatch, WORKER)
    _unattended(monkeypatch)
    root = _fake_hermes_root(tmp_path, monkeypatch)
    worktree = _worktree(tmp_path)
    _sitting_in_install(monkeypatch, root)
    from tools import terminal_tool

    verdict = terminal_tool._run_approval_guards(
        GIT_WRITE, "local", {"env_type": "local"}, force=False, cwd=str(worktree),
    )
    assert verdict.note is None

    with pytest.raises(terminal_tool._Rejected) as rejected:
        terminal_tool._run_approval_guards(
            GIT_WRITE, "local", {"env_type": "local"}, force=False,
            cwd=str(root / "hermes-agent"),
        )
    assert '"status": "blocked"' in rejected.value.result_json
    assert REFUSAL_MARK in rejected.value.result_json


def test_prepared_batch_guard_key_carries_the_workdir(monkeypatch):
    """A batched call must not consume an answer prepared for another workdir."""
    from agent import terminal_approval_batch as batch_module
    from tools import terminal_tool

    seen: list[tuple] = []
    monkeypatch.setattr(terminal_tool, "_get_env_config", lambda: {"env_type": "local"})
    monkeypatch.setattr(terminal_tool, "_docker_has_host_access", lambda config: False)
    monkeypatch.setattr(
        terminal_tool, "_check_all_guards",
        lambda *args: seen.append(args) or {"approved": True},
    )
    batch = MagicMock()
    batch.cancelled.is_set.return_value = False
    batch.agent._interrupt_requested = False
    ref = MagicMock()
    ref.args = {"command": GIT_WRITE, "background": False, "workdir": "S:/ForceAgents/wt/guard"}
    slot = batch_module._TerminalSlot(batch, MagicMock(), 0)
    slot.release.set()

    slot.prepare(ref)

    assert slot.guard_key == (GIT_WRITE, "local", False, "S:/ForceAgents/wt/guard")
    assert seen == [(GIT_WRITE, "local", False, "S:/ForceAgents/wt/guard")]


# Prepare keys a decision on a directory; the call site consumes it with the
# directory the command runs in. Both must resolve to the SAME value, or a
# human "yes" prepared for a call that names no workdir is thrown away and
# re-asked (#t_2b71041e round 2).

PREPARED_YES = {"approved": True, "user_approved": True}


def _prepared_slot(monkeypatch, tmp_path, *, workdir=None, session_cwd=None,
                   config_cwd=None, task_id="t_guard_batch"):
    """A real _TerminalSlot prepared once, with directory policy monkeypatched."""
    from agent import terminal_approval_batch as batch_module
    from tools import terminal_tool

    config_cwd = config_cwd or str(tmp_path / "hermes" / "hermes-agent")
    monkeypatch.setattr(terminal_tool, "_get_env_config",
                        lambda: {"env_type": "local", "cwd": config_cwd})
    monkeypatch.setattr(terminal_tool, "resolve_task_overrides", lambda key: {})
    monkeypatch.setattr(terminal_tool, "get_session_cwd", lambda key: session_cwd)
    monkeypatch.setattr(terminal_tool, "_docker_has_host_access", lambda config: False)
    seen: list[tuple] = []
    monkeypatch.setattr(
        terminal_tool, "_check_all_guards",
        lambda *args: seen.append(args) or dict(PREPARED_YES),
    )
    batch = MagicMock()
    batch.task_id = task_id
    batch.cancelled.is_set.return_value = False
    batch.failure_seen = False
    batch.agent._interrupt_requested = False
    ref = MagicMock()
    ref.args = {"command": GIT_WRITE, "background": False}
    if workdir is not None:
        ref.args["workdir"] = workdir
    slot = batch_module._TerminalSlot(batch, MagicMock(), 0)
    slot.release.set()
    slot.prepare(ref)
    return batch_module, slot, seen


def _consume(slot, batch_module, **kwargs):
    from tools.approval_context import _approval_tool_call_id

    slot_token = batch_module._slot.set(slot)
    call_token = _approval_tool_call_id.set(slot.parsed.ref(slot.batch.task_id).call_id)
    try:
        return batch_module.consume_prepared_guard(*slot.guard_key[:3], **kwargs)
    finally:
        _approval_tool_call_id.reset(call_token)
        batch_module._slot.reset(slot_token)


def test_prepared_batch_with_no_workdir_keys_on_the_session_cwd(monkeypatch, tmp_path):
    """The key carries a directory, not the raw workdir: None would never match."""
    session_cwd = str(_worktree(tmp_path))
    _, slot, seen = _prepared_slot(monkeypatch, tmp_path, session_cwd=session_cwd)

    assert slot.guard_key == (GIT_WRITE, "local", False, session_cwd)
    assert seen == [slot.guard_key]


def test_prepared_decision_is_consumed_by_a_call_that_names_no_workdir(monkeypatch, tmp_path):
    """The human's batched "yes" is reused, not silently discarded and re-asked."""
    session_cwd = str(_worktree(tmp_path))
    batch_module, slot, _ = _prepared_slot(monkeypatch, tmp_path, session_cwd=session_cwd)

    assert _consume(slot, batch_module, cwd=session_cwd) == PREPARED_YES


def test_prepared_decision_is_never_applied_to_a_call_that_runs_elsewhere(monkeypatch, tmp_path):
    """A verdict prepared for one directory is not authority in another."""
    session_cwd = str(_worktree(tmp_path))
    install = str(tmp_path / "hermes" / "hermes-agent")
    batch_module, slot, _ = _prepared_slot(monkeypatch, tmp_path, session_cwd=session_cwd)

    assert _consume(slot, batch_module, cwd=install) is None
    # the decision was not spent by the mismatched consume
    assert _consume(slot, batch_module, cwd=session_cwd) == PREPARED_YES


def test_prepared_decision_never_keys_on_the_process_cwd(monkeypatch, tmp_path):
    """No workdir and no session record: the configured default, never os.getcwd()."""
    root = _fake_hermes_root(tmp_path, monkeypatch)
    _sitting_in_install(monkeypatch, root)
    config_cwd = str(tmp_path / "configured-default")

    _, slot, _ = _prepared_slot(monkeypatch, tmp_path, config_cwd=config_cwd)

    assert slot.guard_key[3] == config_cwd
    assert slot.guard_key[3] != str(root / "hermes-agent")

