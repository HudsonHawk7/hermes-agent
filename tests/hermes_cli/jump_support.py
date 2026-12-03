"""Helpers shared by the jump tests: a fake io, a sandbox builder, and a tree digest."""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import subprocess
from datetime import datetime, timezone, UTC
from pathlib import Path

from hermes_cli import force_live_update as flu
from hermes_cli import jump

NOW = datetime(2026, 12, 2, 22, 0, 0, tzinfo=UTC)
SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40


def git(path: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(path), *args], capture_output=True, text=True, check=False,
        env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"},
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed in {path}: {proc.stderr}")
    return proc.stdout.strip()


def tree_digest(root: Path) -> str:
    """One hash over every path and every byte under ``root`` (the .git folder included)."""
    digest = hashlib.sha256()
    for path in sorted(Path(root).rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_file():
            digest.update(f"F {rel} {path.stat().st_size}\n".encode())
            digest.update(path.read_bytes())
        elif path.is_dir():
            digest.update(f"D {rel}\n".encode())
    return digest.hexdigest()


def drop_links_then_rmtree(root: Path) -> None:
    """Remove junctions first so no rmtree ever walks into a slot through a link."""
    for path in sorted(Path(root).rglob("*"), key=lambda p: -len(p.parts)):
        if jump.is_link(path):
            with contextlib.suppress(OSError):
                jump.remove_junction(path)
    shutil.rmtree(root, ignore_errors=True)


class FakeIO:
    """Records every side effect in order. ``fail[name]`` makes one method fail (an exception, or a
    ``StepResult(False, ...)`` for the methods that return one)."""

    def __init__(self, layout: jump.Layout, *, active: str = "A"):
        self.layout = layout
        self.calls: list[tuple] = []
        self.fail: dict[str, object] = {}
        self.link = active
        self.heads = {"A": SHA_A, "B": SHA_B}
        self.cards: list[flu.RunningCard] = []
        self.live: list[str] = []
        #: The gateway's own guard keeps it running (live work it was not told to interrupt).
        self.stop_refuses = False
        self.busy = False
        self.pid = 100
        self.gateway_up = True
        self.desktop_up = False
        self.desktop_pid = 777
        self.inside: list[str] = []
        self.desktop_exits = True
        self.upstream_info: dict | None = {"sha": SHA_C, "subject": "upstream tip", "behind_count": 3}
        self.fetch_error: str | None = None
        self.fetch_timeouts: list = []
        self.free_gb = 100.0
        self.min_free_gb = 15.0
        self.subjects: dict[str, str] = {}
        self.tracked: tuple[str, str] | None = ("origin", "force/carry")
        self.resolved = SHA_B
        self.check_results: dict[str, flu.StepResult] = {}
        self.swapped = False

    # recording ------------------------------------------------------------------------
    def _do(self, name: str, *args, result=None):
        self.calls.append((name, *args))
        failure = self.fail.get(name)
        if isinstance(failure, list):
            failure = failure.pop(0) if failure else None
        if isinstance(failure, BaseException):
            raise failure
        if isinstance(failure, flu.StepResult):
            return failure
        return result

    def names(self) -> list[str]:
        return [call[0] for call in self.calls]

    def slots_touched(self) -> set[str]:
        slot_calls = {"ensure_slot", "fetch", "resolve_sha", "checkout", "install_python", "complete_source",
                      "install_desktop", "stage_desktop_plugins", "run_check"}
        return {call[1] for call in self.calls if call[0] in slot_calls}

    def now(self):
        return NOW

    @contextlib.contextmanager
    def lock(self):
        self.calls.append(("lock",))
        if self.busy:
            raise jump.JumpRefused("another update holds the lock (pid 4242)")
        try:
            yield
        finally:
            self.calls.append(("unlock",))

    def junction_target(self):
        return self.layout.slot_path(self.link) if self.link else None

    def commit_subject(self, slot, sha):
        return self.subjects.get(sha, f"subject {sha[:7]}")

    def upstream(self, remote, branch):
        self.calls.append(("upstream", remote, branch))
        return self.upstream_info

    def fetch_upstream(self, remote, branch, timeout):
        self.calls.append(("fetch_upstream", remote, branch, timeout))
        return self.fetch_error

    def lower_priority(self):
        return self._do("lower_priority", result=flu.StepResult(True, "below normal priority"))

    def free_space_gb(self):
        return self.free_gb

    def auto_min_free_gb(self):
        return self.min_free_gb

    def lock_holder(self):
        return {"pid": 4242} if self.busy else None

    def head_of(self, path):
        return self.heads.get(Path(path).name, SHA_A)

    def slot_head(self, slot):
        return self.heads[slot]

    # prepare --------------------------------------------------------------------------
    def ensure_slot(self, slot):
        self._do("ensure_slot", slot)

    def fetch(self, slot, remote, branch, timeout=None):
        self.fetch_timeouts.append(timeout)
        self._do("fetch", slot, remote, branch)

    def resolve_sha(self, slot, to, remote, branch):
        self._do("resolve_sha", slot, to)
        return to or self.resolved

    def checkout(self, slot, sha):
        self._do("checkout", slot, sha)
        self.heads[slot] = sha

    def install_python(self, slot):
        return self._do("install_python", slot, result=flu.StepResult(True, "deps ok"))

    def complete_source(self, slot, sha):
        return self._do("complete_source", slot, sha, result=flu.StepResult(True, "first launch ok"))

    def install_desktop(self, slot):
        return self._do("install_desktop", slot, result=flu.StepResult(True, "packed"))

    def stage_desktop_plugins(self, slot):
        return self._do("stage_desktop_plugins", slot, result=flu.StepResult(True, "staged"))

    def run_check(self, slot, name):
        self.calls.append(("run_check", slot, name))
        return self.check_results.get(name) or self._do(f"run_check:{name}", slot, result=flu.StepResult(True, f"{name} ok"))

    # switch ---------------------------------------------------------------------------
    def running_cards(self):
        self.calls.append(("running_cards",))
        return list(self.cards)

    def pause(self):
        return self._do("pause", result=flu.StepResult(True, "hermes paused"))

    def resume(self):
        return self._do("resume", result=flu.StepResult(True, "hermes resumed"))

    def gateway_pid(self):
        return self.pid if self.gateway_up else None

    def gateway_running(self):
        return self.gateway_up

    def gateway_holders(self):
        return [f"pid {self.pid} python.exe"] if self.gateway_up else []

    def live_sessions(self):
        self.calls.append(("live_sessions",))
        return list(self.live)

    def stop_gateway(self, interrupt=False):
        if self.stop_refuses and not interrupt:
            return self._do("stop_gateway", interrupt, result=flu.StepResult(
                False, "gateway stop failed: Refusing to stop the gateway: 1 live session(s) would be interrupted."))
        # A forced failure (``fail["stop_gateway"]``) models a stop that went wrong half way: the gateway is gone.
        self.gateway_up = False
        return self._do("stop_gateway", interrupt, result=flu.StepResult(True, "gateway stopped"))

    def start_gateway(self):
        self.gateway_up = True
        self.pid += 1
        return self._do("start_gateway", result=flu.StepResult(True, "gateway start launched"))

    def prove_gateway(self, old_pid, sha):
        return self._do("prove_gateway", old_pid, sha, result=flu.StepResult(True, f"gateway pid {self.pid} sha {sha[:12]}"))

    def repoint(self, target):
        self._do("repoint", Path(target).name)
        self.link = self.slot_for_path(target)

    def slot_for_path(self, path):
        for name in jump.SLOT_NAMES:
            if Path(self.layout.slot_path(name)) == Path(path):
                return name
        return Path(path).name

    def remove_junction(self):
        self._do("remove_junction")
        self.link = None

    def rename(self, src, dst):
        self._do("rename", Path(src).name, Path(dst).name)
        if Path(dst).name == "hermes-agent":
            self.link = None

    def swap_desktop_plugins(self, kind):
        self._do("swap_desktop_plugins", kind)
        self.swapped = True
        return True

    def restore_desktop_plugins(self):
        self._do("restore_desktop_plugins")
        self.swapped = False

    def write_restart_pending(self, payload):
        self._do("write_restart_pending", payload["slot"])
        jump.atomic_write_json(self.layout.restart_pending_path, payload)

    def clear_restart_pending(self):
        self._do("clear_restart_pending")
        self.layout.restart_pending_path.unlink(missing_ok=True)

    def desktop_running(self):
        return self.desktop_up

    def desktop_holders(self):
        return [f"pid {self.desktop_pid} Hermes.exe"] if self.desktop_up else []

    def wait_for_pid_exit(self, pid, seconds):
        self.calls.append(("wait_for_pid_exit", pid, seconds))
        return self.desktop_exits

    def relaunch_desktop(self, slot):
        return self._do("relaunch_desktop", slot, result=flu.StepResult(True, "Hermes Desktop launched"))

    # adopt ----------------------------------------------------------------------------
    def tracking(self, path):
        return self.tracked

    def processes_inside(self, path):
        return list(self.inside)

    def wait_until_nothing_inside(self, path, seconds):
        self.calls.append(("wait_until_nothing_inside",))
        return not self.inside

    def env_keys(self, old, new):
        return ("oldkey", "newkey")

    def seed_env(self, keys):
        return self._do("seed_env", keys, result=flu.StepResult(True, "installs/newkey -> installs/oldkey"))

    def unseed_env(self, keys):
        self._do("unseed_env", keys)

    def repair_worktrees(self, repo):
        return self._do("repair_worktrees", Path(repo).name, result=flu.StepResult(True, "3 worktree(s) point at slot"))


def fake_layout(tmp_path: Path, *, active: str = "A", sha_a: str = SHA_A) -> jump.Layout:
    """A home with state.json and ACTIVE_SLOT for an adopted pair, as adopt leaves them."""
    layout = jump.Layout(tmp_path / "home")
    layout.slots_root.mkdir(parents=True)
    state = jump.new_state(active, active_sha=sha_a, now=NOW.isoformat(timespec="seconds"))
    jump.save_state(layout, state)
    jump.write_active_file(layout, active)
    return layout


def mark_prepared(layout: jump.Layout, slot: str, sha: str, *, last_ran: str | None = None) -> None:
    state = jump.load_state(layout)
    state["slots"][slot].update({
        "sha": sha, "ready": True, "prepared_at": "t",
        "checks": {n: {"ok": True, "detail": "ok"} for n in jump.CHECK_NAMES},
        "last_ran_sha": last_ran,
    })
    jump.save_state(layout, state)


SLOT_KEYS = {"sha", "subject", "prepared", "checks_ok", "prepared_at", "last_ran_sha"}


def assert_contract(report: dict) -> None:
    """The exact shape Desktop parses: no missing key, no extra key, right types."""
    assert set(report) == {"schema", "active", "slots", "busy", "step", "restart_pending", "upstream", "history",
                           "last_failure"}, sorted(report)
    assert report["schema"] == 1 and report["active"] in ("A", "B")
    assert set(report["slots"]) == {"A", "B"}
    for slot in report["slots"].values():
        assert set(slot) == SLOT_KEYS, sorted(slot)
        for key in ("sha", "subject", "prepared_at", "last_ran_sha"):
            assert slot[key] is None or isinstance(slot[key], str)
        assert isinstance(slot["prepared"], bool) and isinstance(slot["checks_ok"], bool)
    assert isinstance(report["busy"], bool) and (report["step"] is None or isinstance(report["step"], str))
    assert isinstance(report["restart_pending"], bool)
    up = report["upstream"]
    assert up is None or (set(up) == {"sha", "subject", "behind_count"} and isinstance(up["sha"], str)
                          and isinstance(up["subject"], str) and isinstance(up["behind_count"], int))
    assert isinstance(report["history"], list)
    for entry in report["history"]:
        assert set(entry) == {"at", "from", "to", "by", "kind", "outcome"}, sorted(entry)
        assert entry["kind"] in ("switch", "back", "adopt")
        assert entry["outcome"] in ("ok", "rolled_back", "rollback_failed")
    assert report["last_failure"] is None or isinstance(report["last_failure"], str)
