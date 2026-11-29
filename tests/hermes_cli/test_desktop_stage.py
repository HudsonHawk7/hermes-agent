"""A staged Desktop build is a copy. It does not close Desktop, and it does not swap until the app is gone."""

from __future__ import annotations

import json
import sys
from argparse import Namespace
from pathlib import Path

from hermes_cli import desktop_stage
from hermes_cli.desktop_stage import (
    STAGED_DIR_NAME,
    apply_staged_build,
    handle_desktop_stage_action,
    stage_packed_build,
)

ROOT = Path(__file__).resolve().parents[2]


def _pack(root: Path, stamp_commit: str, exe_bytes: bytes = b"new") -> Path:
    unpacked = root / "win-unpacked"
    unpacked.mkdir(parents=True)
    (unpacked / "Hermes.exe").write_bytes(exe_bytes)
    stamp = {
        "commit": stamp_commit,
        "builtAt": "2099-01-01T00:00:00.000Z",
        "version": "9.9.9",
        "updateMechanism": "manual",
    }
    (unpacked / "resources").mkdir()
    (unpacked / "resources" / "install-stamp.json").write_text(json.dumps(stamp), encoding="utf-8")
    return root


def _live(desktop: Path, exe_bytes: bytes = b"live") -> Path:
    live = desktop / "release" / "win-unpacked"
    live.mkdir(parents=True)
    exe = live / "Hermes.exe"
    exe.write_bytes(exe_bytes)
    return exe


def test_stage_copies_beside_release_and_leaves_the_live_app(tmp_path: Path):
    source = _pack(tmp_path / "pack", "abc123")
    desktop = tmp_path / "desktop"
    live = _live(desktop, b"live-bytes")
    before = live.read_bytes()

    receipt = stage_packed_build(source, desktop)

    assert receipt.ok
    assert (desktop / STAGED_DIR_NAME / "install-stamp.json").is_file()
    assert (desktop / STAGED_DIR_NAME / "win-unpacked" / "Hermes.exe").read_bytes() == b"new"
    assert live.read_bytes() == before
    assert list((desktop / "release").iterdir()) == [live.parent]


def test_stage_refuses_a_dir_with_no_executable(tmp_path: Path):
    source = tmp_path / "empty"
    source.mkdir()
    receipt = stage_packed_build(source, tmp_path / "desktop")
    assert not receipt.ok
    assert not (tmp_path / "desktop" / STAGED_DIR_NAME).exists()


def test_apply_does_not_swap_while_the_app_is_still_running(tmp_path: Path):
    desktop = tmp_path / "desktop"
    live = _live(desktop, b"live-bytes")
    stage_packed_build(_pack(tmp_path / "pack", "abc123"), desktop)
    spawned: list[list[str]] = []

    receipt = apply_staged_build(
        desktop,
        wait_pid=4242,
        profile="hera",
        session_id="chat-1",
        wait_fn=lambda _pid: False,
        spawn_fn=lambda argv: spawned.append(argv),
    )

    assert not receipt.ok
    assert spawned == []
    assert live.read_bytes() == b"live-bytes"
    assert not (desktop / ".staged-relaunch.json").exists()


def test_apply_swaps_and_relaunches_only_after_the_app_exits(tmp_path: Path):
    desktop = tmp_path / "desktop"
    _live(desktop, b"live-bytes")
    stage_packed_build(_pack(tmp_path / "pack", "abc123", b"staged-bytes"), desktop)
    spawned: list[list[str]] = []

    receipt = apply_staged_build(
        desktop,
        wait_pid=7,
        profile="hera",
        session_id="chat-9",
        wait_fn=lambda _pid: True,
        spawn_fn=lambda argv: spawned.append(argv),
    )

    promoted = desktop / "release" / "win-unpacked" / "Hermes.exe"
    assert receipt.ok
    assert promoted.read_bytes() == b"staged-bytes"
    assert not (desktop / STAGED_DIR_NAME).exists()
    note = json.loads((desktop / ".staged-relaunch.json").read_text(encoding="utf-8"))
    assert note == {"updated": True, "profile": "hera", "sessionId": "chat-9"}
    assert spawned == [[str(promoted), "--profile", "hera"]]


def test_relaunch_spawn_breaks_away_instead_of_detached_process(monkeypatch):
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append(kwargs)
        return object()

    monkeypatch.setattr(desktop_stage.subprocess, "Popen", fake_popen)
    desktop_stage._spawn(["Hermes.exe", "--profile", "hera"])
    assert calls
    if sys.platform == "win32":
        flags = calls[0]["creationflags"]
        assert flags & 0x01000000  # CREATE_BREAKAWAY_FROM_JOB
        assert not flags & 0x00000008  # not DETACHED_PROCESS
    else:
        assert calls[0].get("start_new_session") is True


def test_stage_command_does_not_kill_and_returns_before_the_stop_path():
    text = (ROOT / "hermes_cli" / "desktop_stage.py").read_text(encoding="utf-8")
    for banned in ("taskkill", "Stop-Process", "kill_process", "_stop_desktop"):
        assert banned not in text
    cmd = (ROOT / "hermes_cli" / "main_desktop.py").read_text(encoding="utf-8")
    cmd_at = cmd.index("def cmd_gui")
    stage_at = cmd.index("handle_desktop_stage_action", cmd_at)
    stop_at = cmd.find("_stop_desktop_processes_locking_build", cmd_at)
    assert stop_at == -1 or stage_at < stop_at


def test_stage_action_prints_the_receipt_and_does_not_need_a_running_app(tmp_path: Path, capsys):
    source = _pack(tmp_path / "pack", "abc123")
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    code = handle_desktop_stage_action(
        Namespace(desktop_action="stage", stage_dir=str(source), wait_pid=None, stage_profile=None, stage_session=None),
        desktop,
    )
    assert code == 0
    assert "Desktop left running" in capsys.readouterr().out
    assert (desktop / STAGED_DIR_NAME / "install-stamp.json").is_file()
