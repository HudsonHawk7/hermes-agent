"""Stand-in commands for the jump sandbox tests (committed: a probe that is not a test does not exist).

``hermes jump`` runs real git, a real junction and a real lock in the sandbox; only the heavy or machine-wide
commands (Python deps, the Desktop pack, the gateway, ``hermes pause``) are replaced by these, through the
``commands`` map in ``slots/jump-config.json``.
"""

from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path


def _head(slot: str) -> str | None:
    proc = subprocess.run(["git", "-C", slot, "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return proc.stdout.strip() if proc.returncode == 0 else None


def build(slot: str) -> int:
    """What the Python deps step would leave in the slot: proof it ran there, at that commit."""
    Path(slot, "built.txt").write_text(_head(slot) or "", encoding="utf-8")
    return 0


def desktop(slot: str) -> int:
    exe = Path(slot, "apps", "desktop", "release", "win-unpacked", "Hermes.exe")
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text(_head(slot) or "", encoding="utf-8")
    return 0


def stage_plugins(slot: str, staged: str) -> int:
    folder = Path(staged, "demo-plugin")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.js").write_text(f"// desktop half from {_head(slot)}\n", encoding="utf-8")
    return 0


def check(slot: str, name: str) -> int:
    if Path(slot, "FAIL_CHECK").is_file():
        print(f"{name} FAILED: FAIL_CHECK present", file=sys.stderr)
        return 1
    head = _head(slot)
    if head is None:
        print(f"{name} FAILED: no commit in {slot}", file=sys.stderr)
        return 1
    print(f"{name} ok {head[:12]}")
    return 0


def log_line(label: str) -> int:
    with open(Path(os.environ["HERMES_HOME"], "quiet-window.log"), "a", encoding="utf-8") as handle:
        handle.write(f"{label}\n")
    return 0


def gateway_stop(home: str) -> int:
    import psutil

    lock = Path(home, "gateway.lock")
    if not lock.is_file():
        return 0
    pid = json.loads(lock.read_text(encoding="utf-8"))["pid"]
    try:
        psutil.Process(pid).kill()
    except psutil.NoSuchProcess:
        pass
    return 0


def gateway_run(home: str, port: int) -> int:
    """A gateway stand-in: writes gateway.lock, serves /health with the folder it started from."""
    root = os.path.realpath(Path(home, "hermes-agent"))
    if Path(root, "BROKEN").is_file():
        print("gateway refuses to start from a BROKEN slot", file=sys.stderr)
        return 3
    body = json.dumps({"pid": os.getpid(), "root": root}).encode()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    Path(home, "gateway.lock").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        time.sleep(1)


def hold(directory: str, ready: str) -> int:
    """Hold every file under ``directory`` open and sit in it: what a running Hermes does to its folder."""
    handles = []
    for path in sorted(Path(directory).rglob("*")):
        if path.is_file() and ".git" not in path.parts:
            try:
                handles.append(open(path, "rb"))
            except OSError:
                pass
    Path(ready).write_text(str(len(handles)), encoding="utf-8")
    while True:
        time.sleep(1)


def hold_lock(root: str, ready: str) -> int:
    """Hold the update lock the way a running ``hermes update`` does."""
    sys.path.insert(0, root)
    from hermes_cli.update_lock import UpdateLock

    lock = UpdateLock(install_root=Path(os.environ["HERMES_HOME"], "slots"))
    if not lock.acquire():
        return 9
    Path(ready).write_text("held", encoding="utf-8")
    while True:
        time.sleep(1)


def main(argv: list[str]) -> int:
    cmd, rest = argv[0], argv[1:]
    table = {
        "build": lambda: build(rest[0]),
        "noop": lambda: 0,
        "desktop": lambda: desktop(rest[0]),
        "stage-plugins": lambda: stage_plugins(rest[0], rest[1]),
        "check": lambda: check(rest[0], rest[1]),
        "pause": lambda: log_line("pause"),
        "resume": lambda: log_line("resume"),
        "gateway-stop": lambda: gateway_stop(rest[0]),
        "gateway-run": lambda: gateway_run(rest[0], int(rest[1])),
        "hold": lambda: hold(rest[0], rest[1]),
        "hold-lock": lambda: hold_lock(rest[0], rest[1]),
    }
    return table[cmd]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
