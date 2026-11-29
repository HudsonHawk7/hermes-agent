"""Stage a packed Desktop build beside the running app, and apply it only after the app has exited.

Landing a build used to close Desktop so the packer could overwrite ``release/``.
A notice is not consent. ``hermes desktop stage <dir>`` copies the pack into
``apps/desktop/staged-build`` and leaves the running window alone. The Restart
now button quits the app itself, then ``apply`` swaps the staged tree in and
relaunches the same profile. This module never kills a process.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

STAGED_DIR_NAME = "staged-build"
RELAUNCH_FILE_NAME = ".staged-relaunch.json"
STAMP_FILE_NAME = "install-stamp.json"
_EXE_NAMES = ("Hermes.exe", "hermes.exe", "Hermes", "hermes")
_UNPACKED_NAMES = {
    "win-unpacked",
    "win-ia32-unpacked",
    "win-arm64-unpacked",
    "linux-unpacked",
    "mac",
    "mac-arm64",
}


class StageReceipt:
    def __init__(self, ok: bool, message: str, staged: Path | None = None, exe: Path | None = None):
        self.ok = ok
        self.message = message
        self.staged = staged
        self.exe = exe


def find_packed_exe(root: Path) -> Path | None:
    """The packed Hermes executable, at the root or one folder down. None if it isn't there."""
    if not root.is_dir():
        return None
    for name in _EXE_NAMES:
        direct = root / name
        if direct.is_file():
            return direct
    try:
        children = list(root.iterdir())
    except OSError:
        return None
    for child in children:
        if not child.is_dir():
            continue
        for name in _EXE_NAMES:
            candidate = child / name
            if candidate.is_file():
                return candidate
        mac = child / "Contents" / "MacOS" / "Hermes"
        if mac.is_file():
            return mac
    return None


def find_stamp(root: Path) -> Path | None:
    exe = find_packed_exe(root)
    candidates = [root / STAMP_FILE_NAME, root / "resources" / STAMP_FILE_NAME]
    if exe is not None:
        candidates.append(exe.parent / "resources" / STAMP_FILE_NAME)
    for path in candidates:
        if path.is_file():
            return path
    return None


def stage_packed_build(source: Path, desktop_dir: Path) -> StageReceipt:
    """Copy a packed build next to ``release/``. Does not touch the running app or ``release/``."""
    source = source.expanduser().resolve()
    desktop_dir = desktop_dir.resolve()
    dest = desktop_dir / STAGED_DIR_NAME
    if not source.is_dir():
        return StageReceipt(False, f"packed dir not found: {source}")
    if source == dest:
        return StageReceipt(False, "source is already the staged build")
    exe = find_packed_exe(source)
    if exe is None:
        return StageReceipt(False, f"no Hermes executable in {source}")
    stamp = find_stamp(source)
    if stamp is None:
        return StageReceipt(False, f"no {STAMP_FILE_NAME} in {source}")
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest)
    canonical = dest / STAMP_FILE_NAME
    if not canonical.is_file():
        shutil.copy2(stamp, canonical)
    return StageReceipt(
        True,
        f"staged: {dest} (Desktop left running; click Restart now)",
        staged=dest,
        exe=find_packed_exe(dest),
    )


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os_kill = __import__("os").kill
        os_kill(pid, 0)
    except OSError:
        return False
    return True


def wait_until_pid_gone(pid: int, *, timeout_s: float = 30.0, poll_s: float = 0.2) -> bool:
    deadline = time.monotonic() + timeout_s
    while True:
        if not pid_alive(pid):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll_s)


def _unpacked_folder_name(exe: Path) -> str:
    if exe.parent.name in _UNPACKED_NAMES:
        return exe.parent.name
    if sys.platform == "win32":
        return "win-unpacked"
    if sys.platform == "darwin":
        return "mac"
    return "linux-unpacked"


def _profile_args(profile: str | None) -> list[str]:
    if not profile:
        return []
    return ["--profile", profile]


def _spawn(argv: list[str]) -> None:
    """Start the relaunched app so it outlives this helper.

    DETACHED_PROCESS drops the console and keeps the child in the parent's
    job, so the new Desktop can die with us. Break away instead, and retry
    without that bit if the job forbids it.
    """
    if sys.platform != "win32":
        subprocess.Popen(argv, close_fds=True, start_new_session=True)
        return
    from hermes_cli._subprocess_compat import (
        windows_detach_flags,
        windows_detach_flags_without_breakaway,
    )

    try:
        subprocess.Popen(argv, close_fds=True, creationflags=windows_detach_flags())
    except OSError:
        subprocess.Popen(
            argv,
            close_fds=True,
            creationflags=windows_detach_flags_without_breakaway(),
        )


def write_relaunch(desktop_dir: Path, profile: str | None, session_id: str | None) -> Path:
    path = desktop_dir / RELAUNCH_FILE_NAME
    path.write_text(
        json.dumps({"updated": True, "profile": profile, "sessionId": session_id}),
        encoding="utf-8",
    )
    return path


def promote_staged_unpacked(desktop_dir: Path, staged: Path) -> Path:
    """Move the staged unpacked tree onto ``release/<platform>-unpacked``.

    The running app must already be gone. On failure the previous tree is put back.
    """
    exe = find_packed_exe(staged)
    if exe is None:
        raise OSError("staged build has no executable")
    unpacked = exe.parent
    release = desktop_dir / "release"
    release.mkdir(exist_ok=True)
    folder_name = _unpacked_folder_name(exe)
    live = release / folder_name
    aside = release / f"{folder_name}.previous"
    if aside.exists():
        shutil.rmtree(aside)
    moved_aside = False
    try:
        if live.exists():
            live.rename(aside)
            moved_aside = True
        if unpacked.resolve() == staged.resolve():
            staged.rename(live)
        else:
            unpacked.rename(live)
            shutil.rmtree(staged, ignore_errors=True)
    except OSError:
        if moved_aside and aside.exists() and not live.exists():
            aside.rename(live)
        raise
    promoted = live / exe.name
    if not promoted.is_file():
        raise OSError(f"promoted executable missing: {promoted}")
    return promoted


def apply_staged_build(
    desktop_dir: Path,
    *,
    wait_pid: int | None = None,
    profile: str | None = None,
    session_id: str | None = None,
    wait_fn=None,
    spawn_fn=None,
) -> StageReceipt:
    """Swap the staged build in after ``wait_pid`` is gone, then relaunch. Never kills."""
    desktop_dir = Path(desktop_dir)
    staged = desktop_dir / STAGED_DIR_NAME
    exe = find_packed_exe(staged)
    if exe is None:
        return StageReceipt(False, "no staged Hermes executable")
    if wait_pid:
        gone = (wait_fn or wait_until_pid_gone)(int(wait_pid))
        if not gone:
            return StageReceipt(False, f"desktop pid {wait_pid} still running; not swapping")
    live_before = find_packed_exe(desktop_dir / "release")
    spawn = spawn_fn or _spawn
    try:
        promoted = promote_staged_unpacked(desktop_dir, staged)
    except OSError as exc:
        fallback = live_before or find_packed_exe(desktop_dir / "release")
        if fallback is not None and fallback.is_file():
            spawn([str(fallback), *_profile_args(profile)])
        return StageReceipt(False, f"swap failed, live app kept: {exc}")
    write_relaunch(desktop_dir, profile, session_id)
    spawn([str(promoted), *_profile_args(profile)])
    return StageReceipt(True, "updated", exe=promoted)


def handle_desktop_stage_action(args, desktop_dir: Path) -> int:
    action = getattr(args, "desktop_action", None)
    if action == "stage":
        source = getattr(args, "stage_dir", None)
        if not source:
            print("usage: hermes desktop stage <packed-dir>", file=sys.stderr)
            return 2
        receipt = stage_packed_build(Path(source), desktop_dir)
        print(receipt.message)
        return 0 if receipt.ok else 1
    if action == "apply-staged":
        receipt = apply_staged_build(
            desktop_dir,
            wait_pid=getattr(args, "wait_pid", None),
            profile=getattr(args, "profile", None) or getattr(args, "stage_profile", None),
            session_id=getattr(args, "session_id", None) or getattr(args, "stage_session", None),
        )
        print(receipt.message)
        return 0 if receipt.ok else 1
    print("usage: hermes desktop stage <packed-dir>", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hermes_cli.desktop_stage")
    sub = parser.add_subparsers(dest="cmd", required=True)
    stage = sub.add_parser("stage")
    stage.add_argument("source")
    stage.add_argument("--desktop-dir", required=True)
    apply_parser = sub.add_parser("apply")
    apply_parser.add_argument("--desktop-dir", required=True)
    apply_parser.add_argument("--wait-pid", type=int, default=None)
    apply_parser.add_argument("--profile", default=None)
    apply_parser.add_argument("--session-id", default=None)
    args = parser.parse_args(argv)
    desktop_dir = Path(args.desktop_dir)
    if args.cmd == "stage":
        receipt = stage_packed_build(Path(args.source), desktop_dir)
    else:
        receipt = apply_staged_build(
            desktop_dir,
            wait_pid=args.wait_pid,
            profile=args.profile,
            session_id=args.session_id,
        )
    print(receipt.message)
    return 0 if receipt.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
