"""The live adapter for ``hermes jump``: every side effect of prepare, switch, back and adopt.

Tests construct it on a temp home with ``run``/``popen`` replaced, or override the commands in
``<home>/slots/jump-config.json`` (``{"commands": {"<name>": [argv, ...]}, "health_url": ..., "budgets": {...}}``).
A command entry is an argv list, or ``{"argv": [...], "cwd": "..."}``. ``{slot}``, ``{slot_name}``, ``{sha}``,
``{home}``, ``{junction}``, ``{python}`` and ``{next}`` are substituted.

This module is imported by the switch helper from ``slots/.jump``: pull in nothing but the stdlib and
``force_live_update`` / ``update_lock`` at module level. Prepare-only imports (``pm``, ``update_custody``)
are lazy.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone, UTC
from pathlib import Path

from hermes_cli import force_live_update as flu
from hermes_cli.jump import (
    AUTO_MIN_FREE_GB,
    SLOT_NAMES,
    JumpRefused,
    Layout,
    atomic_write_json,
    is_link,
    make_junction,
    remove_junction,
    same_path,
)

StepResult = flu.StepResult

GIT_NO_DETACH = ("-c", "gc.autoDetach=false", "-c", "maintenance.auto=false")
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
STOP_BUDGET_SECONDS = 60
RENAME_TRIES = 3
DEPS_BOOT = (
    # argv: <code root>, <project root>, then venv_sync's own flags. The code root is the checkout whose
    # venv_sync runs; the project root is the slot whose environment it syncs (they differ when a slot
    # predates an option and the running install's sync carries its selection in — see DEPS_HELP).
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from hermes_cli.venv_sync import main; sys.exit(main(['--project-root', sys.argv[2], *sys.argv[3:]]))"
)
#: Asks a slot's own ``venv_sync`` what its command line takes. 12/3 03:52: slot A's tree predated
#: ``--carry-from``, so its sync exited 2 on the flag and left A NOT READY (and rollback refused).
DEPS_HELP = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from hermes_cli.venv_sync import main; sys.exit(main(['--help']))"
)
STAGE_BOOT = (
    "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
    "from hermes_cli.desktop_plugin_halves import reconcile_desktop_halves; "
    "reconcile_desktop_halves(Path(sys.argv[2]), Path(sys.argv[3]))"
)
# The slot's own Desktop build, exactly as `hermes update` builds it (hermes_cli/source_build.py):
# node-deps.mjs prepares the locked node_modules AND the Electron runtime (pnpm 12 skips Electron's
# install script), then the update's desktop step stages, packs and promotes apps/desktop/release.
# Not build_update_products: that also migrates every profile home, which must wait for the switch.
# No braces: every argv passes through str.format in _subst.
DESKTOP_BOOT = (
    "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); root = Path(sys.argv[1]); "
    "from hermes_cli.source_build import _build_desktop_product, prepare_source_dependencies, "
    "source_build_env, source_frontends; "
    "env = source_build_env(explicit=True, verify=False); "
    "prepare_source_dependencies(root, source_frontends(root) + ('apps/desktop',), env=env, explicit=True); "
    "_build_desktop_product(root, env, lambda message: None)"
)
IMPORT_SMOKE = "import gateway.run"
RESOLVE_BOOT = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from pm.environments import project_python; print(project_python(sys.argv[1]))"
)


def _pm_tree_digest(root: Path) -> str | None:
    """A digest of the ``pm`` package in *root*, or ``None`` when there is no tree to compare.

    Two slots may only use each other's ``venv_sync`` when they run the same PM: what a dependency
    selection means (and how it is carried) is PM's, so a different tree would sync the slot by rules
    it never had. ``__pycache__`` is excluded — bytecode says nothing about the rules.
    """
    pm = Path(root) / "pm"
    if not pm.is_dir():
        return None
    digest = hashlib.sha256()
    for path in sorted(p for p in pm.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(path.relative_to(pm).as_posix().encode("utf-8"))
        digest.update(b"\0")
        try:
            digest.update(hashlib.sha256(path.read_bytes()).digest())
        except OSError:
            return None
    return digest.hexdigest()


def install_key(project_root: Path) -> str:

    """The same key ``pm.environments.install_key`` computes; a test pins the two together. Copied
    because the helper cannot import ``pm`` once the live folder has moved."""
    return hashlib.sha256(str(Path(project_root).resolve()).encode("utf-8")).hexdigest()[:16]


_NOISE_LINE = re.compile(
    r"^(at\s|File \"|Traceback \(most recent call last\)|\^+$|~+$|Node\.js v\d"
    r"|subprocess\.CalledProcessError\b|.*returned non-zero exit status -?\d+)"
)
_ERROR_LINE = re.compile(r"(?i)\b(error|exception|failed|cannot|refused|denied|missing|not found|invalid)\b|ERR_[A-Z_]+")


def _error_line(stdout: str, stderr: str) -> str:
    """The line that says what went wrong: the last error-like line of the whole output that is not a
    stack frame or a wrapper's 'returned non-zero exit status', else the last such content line. A
    Node failure ends in stack frames and a Python one in the CalledProcessError that wrapped its
    child, so the last line alone names neither."""
    lines = [line.strip() for line in f"{stdout}\n{stderr}".splitlines() if line.strip()]
    content = [line for line in lines if not _NOISE_LINE.match(line)]
    pick = next((line for line in reversed(content) if _ERROR_LINE.search(line)), None)
    return (pick or (content or lines or [""])[-1])[:300]


def _default_run(argv, **kwargs):
    kwargs.setdefault("capture_output", True)
    kwargs.setdefault("text", True)
    # A child prints UTF-8; decoding it as the console code page raised UnicodeDecodeError inside the
    # reader thread and silently lost the child's output (rehearsal, adopt helper).
    kwargs.setdefault("encoding", "utf-8")
    kwargs.setdefault("errors", "replace")
    if os.name == "nt":
        kwargs["creationflags"] = int(kwargs.get("creationflags", 0)) | flu.CREATE_NO_WINDOW
    try:
        from hermes_cli import update_custody
    except ImportError:
        return subprocess.run(list(argv), check=False, **kwargs)
    return update_custody.run(argv, **kwargs)


_SYNCHRONIZE = 0x00100000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
_ERROR_INVALID_PARAMETER = 87  # OpenProcess says this for a pid that no longer exists

# Generated into slots\.jump\ and run through explorer.exe, which puts the gateway in the signed-in user's
# session, hidden. The home is found from where the script sits (home\slots\.jump\), never from the
# environment, and the code is reached through the home launcher, which goes through the hermes-agent junction.
GATEWAY_START_VBS = r"""' Starts the Hermes gateway for the home this script sits in, hidden, in the signed-in user's session.
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
home = fso.GetParentFolderName(fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName)))
logDir = home & "\logs"
If Not fso.FolderExists(logDir) Then fso.CreateFolder logDir
logPath = logDir & "\gateway-restart.log"
launcher = home & "\bin\hermes.exe"
q = Chr(34)
Set f = fso.OpenTextFile(logPath, 8, True): f.WriteLine Now & "  jump start requested": f.Close
If Not fso.FileExists(launcher) Then
    Set f = fso.OpenTextFile(logPath, 8, True): f.WriteLine Now & "  jump start refused: " & launcher & " is missing": f.Close
    WScript.Quit 2
End If
rc = sh.Run("cmd /c " & q & q & launcher & q & " gateway restart --yes --detach >> " & q & logPath & q & " 2>&1" & q, 0, True)
Set f = fso.OpenTextFile(logPath, 8, True): f.WriteLine Now & "  jump start exit " & rc: f.Close
"""


#: ``gateway/status.py`` ``_RUNTIME_STATUS_STALE_TTL_S``: past it the record's liveness claim is suspect.
LIVE_STATE_TTL_SECONDS = 120


def _describe_unit(unit: dict) -> str:
    """The fields ``update_cmd_drain_report.describe_active_work_unit`` names (the helper cannot import it)."""
    kind = str(unit.get("kind") or "work")
    name = {"cron": unit.get("job_id"), "delegation": unit.get("delegation_id")}.get(kind, unit.get("session"))
    elapsed = unit.get("elapsed_s")
    label = {"chat": "chat turn", "cron": "cron job", "delegation": "background delegation"}.get(kind, f"{kind} run")
    return f"{label} {name or '?'}" + (f", running {int(elapsed)}s" if isinstance(elapsed, (int, float)) else "")


def lock_holder_label(record: dict | None) -> str | None:
    """``pid 4242 python.exe`` for a ``gateway.lock`` record, or None when it names no pid.

    The record (``gateway/status.py``) carries the pid and the argv the gateway was started with, so a
    refusal can name the holder even when the helper runs on a bare interpreter with no psutil: the
    executable in its own argv is the process name. The kind ("gateway") stands in when argv is absent."""
    if not isinstance(record, dict):
        return None
    pid = record.get("pid")
    if pid is None:
        return None
    argv = record.get("argv") or []
    name = os.path.basename(str(argv[0])) if isinstance(argv, list) and argv else ""
    return f"pid {pid} {name or record.get('kind') or 'process'}"


class RealJumpIO:
    def __init__(self, layout: Layout, *, run=None, popen=None, sleep=time.sleep, now=None,
                 config: dict | None = None, base_python: str | None = None):
        self.layout = layout if (layout.slot_paths or layout.junction_path is not None) else Layout.for_home(layout.home)
        self.run = run or _default_run
        self.popen = popen or flu.hidden_popen
        self.sleep = sleep
        self._now = now or (lambda: datetime.now(UTC))
        self.config = config if config is not None else self._load_config()
        self.base_python = base_python or getattr(sys, "_base_executable", None) or sys.executable
        self._swap: tuple | None = None

    # --- plumbing ----------------------------------------------------------------------

    def _load_config(self) -> dict:
        try:
            return json.loads(self.layout.config_path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise JumpRefused(f"{self.layout.config_path} is unreadable: {exc}") from exc

    def now(self) -> datetime:
        return self._now()

    def _budget(self, name: str, default: float) -> float:
        return float((self.config.get("budgets") or {}).get(name, default))

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["HERMES_HOME"] = str(self.layout.home)
        return env

    def _subst(self, text: str, slot: str | None, sha: str | None) -> str:
        values = {
            "home": str(self.layout.home), "junction": str(self.layout.junction),
            "python": self.base_python, "next": str(self.layout.desktop_plugins_next),
            "sha": sha or "", "slot": str(self.layout.slot_path(slot)) if slot else "", "slot_name": slot or "",
        }
        return text.format(**values)

    def home_launcher(self) -> Path:
        """The launcher that sits outside the slots: ``<home>/bin/hermes.exe`` (``hermes`` on POSIX).

        Its embedded bootstrap puts the ``hermes-agent`` folder (the junction, not a slot) on ``sys.path``
        (``hermes_cli/_launchers.py``: ``sys.path.insert(0, root)`` at lines 66 and 504, with ``root`` the
        checkout the home was installed from), so it runs whichever slot the junction points at. A
        ``hermes.cmd`` beside it is an older home's leftover that can name a tool folder that no longer
        exists, so it is never used, not even as a fallback.
        """
        return self.layout.home / "bin" / ("hermes.exe" if os.name == "nt" else "hermes")

    def require_home_launcher(self) -> Path:
        launcher = self.home_launcher()
        if not launcher.is_file():
            raise JumpRefused(
                f"the home launcher {launcher} is missing; run `hermes` once from a working install to publish it"
            )
        return launcher

    def launcher(self, root: Path) -> Path:
        name = "hermes.exe" if os.name == "nt" else "hermes"
        return Path(root) / ".hermes" / "bin" / name

    def slot_python(self, slot: str) -> Path:
        """The interpreter that runs this slot's code: what the slot's own ``pm`` answers for the slot, the
        same call prepare makes from the main process.

        The switch/adopt helper is a copy beside a stub package and cannot import ``pm``, so the slot's
        checkout is asked on a bare interpreter instead. Nothing is guessed: an in-tree ``venv`` does not
        win over PM's answer, and a slot that cannot answer is an error naming why.
        """
        root = self.layout.slot_path(slot)
        try:
            proc = self.run([self.base_python, "-I", "-c", RESOLVE_BOOT, str(root)], cwd=str(root), env=self._env())
        except OSError as exc:
            raise JumpRefused(f"cannot resolve the interpreter of slot {slot}: cannot start {self.base_python}: {exc}") from exc
        answer = ((proc.stdout or "").strip().splitlines() or [""])[-1].strip()
        if proc.returncode != 0 or not answer:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise JumpRefused(
                f"cannot resolve the interpreter of slot {slot} through its pm: "
                f"{detail[-1][:300] if detail else f'exit {proc.returncode}'}"
            )
        return Path(answer)

    def accepts_carry_from(self, root: Path) -> bool:
        """Whether the checkout at *root* has a ``venv_sync`` that takes ``--carry-from``.

        Asked of that checkout's own code, exactly as its slot would run it: a usage without the flag
        means the tree predates the option, and a tree that cannot answer has no interface to use.
        """
        root = Path(root)
        try:
            proc = self.run([self.base_python, "-I", "-c", DEPS_HELP, str(root)], cwd=str(root), env=self._env())
        except OSError:
            return False
        answer = f"{proc.stdout or ''}\n{proc.stderr or ''}"
        return proc.returncode == 0 and "--carry-from" in answer

    def _carry_code(self, slot: str, root: Path, running: Path) -> Path:
        """Which checkout's ``venv_sync`` carries the running selection into *root*.

        The slot's own code, unless it predates ``--carry-from`` (12/3 03:52: slot A's sync exited 2 on
        the flag, left A NOT READY, and the rollback refused). Then the running install's sync may do it,
        but only when both slots run the same ``pm``: a different PM would sync the slot by rules it never
        had. Anything else refuses by name instead of guessing.
        """
        if self.accepts_carry_from(root):
            return root
        target_pm = _pm_tree_digest(root)
        if target_pm is not None and target_pm == _pm_tree_digest(running):
            return running
        raise JumpRefused(
            f"slot {slot} predates --carry-from: its own venv_sync cannot take the running install's "
            f"dependency selection, and its pm tree is not the running slot's, so the running install's "
            f"sync may not stand in. Update slot {slot} so its code knows --carry-from, then prepare again."
        )

    def _default_commands(self, name: str, slot: str | None, sha: str | None = None) -> list:
        root = self.layout.slot_path(slot) if slot else self.layout.junction
        launcher = str(self.launcher(root))
        if name == "python_deps":
            running = self.junction_target() if slot else None
            same = running is not None and os.path.normcase(str(running)) == os.path.normcase(os.path.realpath(root))
            if slot is None or running is None or same:
                return [[self.base_python, "-I", "-c", DEPS_BOOT, str(root), str(root)]]
            code = self._carry_code(slot, Path(root), running)
            return [[self.base_python, "-I", "-c", DEPS_BOOT, str(code), str(root), "--carry-from", str(running)]]
        if name == "complete_source":
            return [[launcher, "skills", "list"]]
        if name == "desktop":
            if self.layout.junction_path is not None:
                # A tree slot carries its own sealed Python payload (GM 12/3 04:15: one Python per slot,
                # never a shared %LOCALAPPDATA%\hermes\installs\<key>): the documented bundled recipe
                # builds the payload inside the slot and packs the app over it.
                script = root / "scripts" / "bundles" / "desktop.py"
                commit = sha or self._head_or_empty(root)
                # Settings stay in the one home (GM 12/3: build_slot_a|b hold builds, never a copy of
                # his settings): the app is pointed at the home at build time, so no launcher can miss it.
                settings = json.dumps({"HERMES_DESKTOP_USER_DATA_DIR": self.layout.home.as_posix()})
                # ``_subst`` runs str.format over every command value, so the JSON's braces are doubled.
                settings = settings.replace("{", "{{").replace("}", "}}")
                return [{"argv": [str(self.slot_python(slot)), str(script), "--repo", str(root),
                                  "--commit", commit, "--variant", "bundled", "--clean"],
                         "cwd": str(root), "env": {"HERMES_DESKTOP_VARIANT": "bundled",
                                                   "HERMES_BUNDLE_ENV_JSON": settings}}]
            # PM inside the slot picks the pinned node and pnpm; the jump keeps no second recipe.
            return [{"argv": [str(self.slot_python(slot)), "-c", DESKTOP_BOOT, str(root)], "cwd": str(root)}]
        if name == "stage_plugins":
            return [[str(self.slot_python(slot)), "-c", STAGE_BOOT, str(root), str(self.layout.home),
                     str(self.layout.desktop_plugins_next)]]
        if name == "check_version":
            return [[launcher, "--version"]]
        if name == "check_plugins":
            return [[launcher, "plugins", "list"]]
        if name == "check_gateway_import":
            return [{"argv": [str(self.slot_python(slot)), "-c", IMPORT_SMOKE], "cwd": str(root)}]
        if name == "pause":
            return [[str(self.require_home_launcher()), *flu.pause_argv()[1:]]]
        if name == "resume":
            return [[str(self.require_home_launcher()), *flu.resume_argv()[1:]]]
        if name == "gateway_stop":
            # No --yes: the gateway's own guard refuses (no terminal to ask on) while a turn, cron job or
            # delegation is live, so a switch never cuts a session it did not see in its precheck.
            return [[str(self.require_home_launcher()), "gateway", "stop"]]
        if name == "gateway_stop_now":
            return [[str(self.require_home_launcher()), "gateway", "stop", "--yes"]]
        raise KeyError(name)

    def _raw_commands(self, name: str, slot: str | None, sha: str | None) -> list:
        """The step's command entries: the config's override, else the real default (built once per run)."""
        overrides = self.config.get("commands") or {}
        raw = overrides.get(name)
        if raw is None and name == "gateway_stop_now":
            raw = overrides.get("gateway_stop")
        if raw is None:
            raw = self._default_commands(name, slot, sha)
        return raw

    def commands(self, name: str, slot: str | None = None, sha: str | None = None, *,
                 raw: list | None = None) -> list[tuple[list[str], str]]:
        """``[(argv, cwd)]`` for a named step: the config's override, else the real default."""
        raw = self._raw_commands(name, slot, sha) if raw is None else raw
        out = []
        for entry in raw:
            argv, cwd = (entry["argv"], entry.get("cwd")) if isinstance(entry, dict) else (entry, None)
            argv = [self._subst(str(a), slot, sha) for a in argv]
            cwd = self._subst(cwd, slot, sha) if cwd else (
                str(self.layout.slot_path(slot)) if slot else str(self.layout.home))
            out.append((argv, cwd))
        return out

    def command_env(self, name: str, slot: str | None = None, sha: str | None = None, *,
                    raw: list | None = None) -> dict[str, str]:
        """The per-command environment overrides a step declares (``{"env": {...}}``), substitutions applied."""
        raw = self._raw_commands(name, slot, sha) if raw is None else raw
        merged: dict[str, str] = {}
        for entry in raw:
            if isinstance(entry, dict) and entry.get("env"):
                merged.update({str(key): self._subst(str(value), slot, sha) for key, value in entry["env"].items()})
        return merged

    def _run_commands(self, name: str, slot: str | None = None, sha: str | None = None, *,
                      env: dict | None = None) -> StepResult:
        last = ""
        try:
            raw = self._raw_commands(name, slot, sha)
            steps = self.commands(name, slot, sha, raw=raw)
            overrides = self.command_env(name, slot, sha, raw=raw)
        except JumpRefused as exc:
            return StepResult(False, f"{name}: {exc}")
        for argv, cwd in steps:
            step_env = {**(env or self._env()), **overrides}
            try:
                proc = self.run(argv, cwd=cwd, env=step_env)
            except OSError as exc:
                return StepResult(False, f"{name}: cannot start {argv[0]}: {exc}")
            last = ((proc.stdout or "").strip().splitlines() or [""])[-1][:200]
            if proc.returncode != 0:
                line = _error_line(proc.stdout or "", proc.stderr or "") or f"exit {proc.returncode}"
                kept = self._keep_failed_output(name, slot, argv, cwd, proc)
                return StepResult(False, f"{name}: {Path(argv[0]).name} exit {proc.returncode}: {line}{kept}")
        return StepResult(True, last or f"{name} ok")

    def _keep_failed_output(self, name: str, slot: str | None, argv: list, cwd: str | None, proc) -> str:
        """Write a failed step's whole output to ``slots\\logs\\<step>-<slot>.log`` (replaced each time)
        and return the suffix that names it, or "" when it cannot be written."""
        log = self.layout.slots_root / "logs" / f"{name}-{slot or 'home'}.log"
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(
                f"argv: {argv}\ncwd: {cwd}\nexit: {proc.returncode}\n\n--- stdout ---\n{proc.stdout or ''}"
                f"\n--- stderr ---\n{proc.stderr or ''}\n", encoding="utf-8")
        except OSError:
            return ""
        return f" (full output: {log})"

    def _head_or_empty(self, path: Path) -> str:
        """The checkout's HEAD, or "" — a slot without a checkout is the step's refusal to make, not ours."""
        try:
            proc = self._git(path, "rev-parse", "HEAD")
        except OSError:
            return ""
        return (proc.stdout or "").strip() if proc.returncode == 0 else ""

    def _git(self, path: Path, *args: str):
        return self.run(["git", *GIT_NO_DETACH, "-C", str(path), *args], env=self._env())

    # --- lock, links, heads ------------------------------------------------------------

    @contextlib.contextmanager
    def lock(self):
        """The one update lock: marker plus kernel lock, on the slots folder, so ``hermes update`` and any
        other jump refuse while this holds."""
        from hermes_cli.update_lock import UpdateLock, describe_holder

        self.layout.slots_root.mkdir(parents=True, exist_ok=True)
        held = UpdateLock(install_root=self.layout.slots_root)
        if not held.acquire():
            raise JumpRefused(f"another update holds the lock ({describe_holder(held.holder)})")
        try:
            yield held
        finally:
            held.release()

    def junction_target(self) -> Path | None:
        if not is_link(self.layout.junction):
            return None
        return Path(os.path.realpath(self.layout.junction))

    def head_of(self, path: Path) -> str | None:
        proc = self._git(path, "rev-parse", "HEAD")
        return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None

    def slot_head(self, slot: str) -> str | None:
        return self.head_of(self.layout.slot_path(slot))

    def rename(self, src: Path, dst: Path) -> None:
        last: OSError | None = None
        for attempt in range(RENAME_TRIES):
            try:
                os.rename(src, dst)
                return
            except OSError as exc:
                last = exc
                if attempt + 1 < RENAME_TRIES:
                    self.sleep(0.5)
        raise last  # type: ignore[misc]

    def repoint(self, target: Path) -> None:
        """Point ``hermes-agent`` at ``target``: build ``hermes-agent.next`` first, swap it in, and put the
        old junction back if the swap fails. The live junction is untouched when the new one cannot be made."""
        live = self.layout.junction
        nxt = live.with_name(live.name + ".next")
        prev = live.with_name(live.name + ".prev")
        for leftover in (nxt, prev):
            if is_link(leftover):
                remove_junction(leftover)
            elif leftover.exists():
                raise OSError(f"{leftover} is a real folder; refusing to touch it")
        had_old = is_link(live)
        if live.exists() and not had_old:
            raise OSError(f"{live} is a real folder, not a junction; refusing to touch it")
        make_junction(nxt, Path(target))
        if had_old:
            self.rename(live, prev)
        try:
            self.rename(nxt, live)
        except OSError:
            if is_link(nxt):
                remove_junction(nxt)
            if had_old and not live.exists():
                self.rename(prev, live)
            raise
        if had_old and is_link(prev):
            remove_junction(prev)

    def remove_junction(self) -> None:
        remove_junction(self.layout.junction)

    # --- prepare -----------------------------------------------------------------------

    def ensure_slot(self, slot: str) -> None:
        path = self.layout.slot_path(slot)
        if (path / ".git").exists():
            return
        if path.exists() and any(path.iterdir()):
            raise JumpRefused(f"{path} exists but is not a checkout; refusing to use it")
        active = self.junction_target()
        if active is None:
            raise JumpRefused("hermes-agent is not a junction; nothing to clone the new slot from")
        self.layout.slots_root.mkdir(parents=True, exist_ok=True)
        cloned = self.run(["git", *GIT_NO_DETACH, "clone", "--no-checkout", str(active), str(path)],
                          cwd=str(self.layout.slots_root), env=self._env())
        if cloned.returncode != 0:
            raise JumpRefused(f"git clone of the active slot failed: {(cloned.stderr or '').strip()[-300:]}")
        self._copy_remotes(active, path)

    def _copy_remotes(self, source: Path, target: Path) -> None:
        """Give the new slot the active slot's remotes, not the clone's ``origin = <active folder>``.

        The tracking remote is often not ``origin`` (the live install tracks ``hyperdrive`` while ``origin`` is
        the public fork), and the live checkout is a blob:none partial clone: without its ``promisor`` /
        ``partialclonefilter`` / ``extensions.partialclone`` settings a blob the clone lacks fails the checkout
        instead of being fetched lazily."""
        listing = self._git(source, "config", "--local", "--get-regexp", r"^(remote\..*|extensions\.partialclone)$")
        if listing.returncode not in (0, 1):
            raise JumpRefused(f"cannot read the remotes of {source}: {(listing.stderr or '').strip()[-300:]}")
        entries = [line.split(" ", 1) for line in (listing.stdout or "").splitlines() if " " in line]
        self._git(target, "config", "--local", "--remove-section", "remote.origin")
        for key, value in entries:
            mode = "--replace-all" if key == "extensions.partialclone" else "--add"
            if key == "extensions.partialclone":
                self._git(target, "config", "--local", "core.repositoryformatversion", "1")
            added = self._git(target, "config", "--local", mode, key, value)
            if added.returncode != 0:
                raise JumpRefused(f"cannot copy {key} into slot {target.name}: {(added.stderr or '').strip()[-300:]}")

    def fetch(self, slot: str, remote: str, branch: str, timeout: float | None = None) -> None:
        argv = ["git", *GIT_NO_DETACH, "-C", str(self.layout.slot_path(slot)), "fetch", "--quiet", remote, branch]
        try:
            proc = self.run(argv, env=self._env(), **({"timeout": timeout} if timeout else {}))
        except subprocess.TimeoutExpired as exc:
            raise JumpRefused(f"git fetch {remote} {branch} timed out after {timeout:g} s") from exc
        if proc.returncode != 0:
            raise JumpRefused(f"git fetch {remote} {branch} failed: {(proc.stderr or proc.stdout or '').strip()[-300:]}")

    def commit_subject(self, slot: str, sha: str) -> str | None:
        proc = self._git(self.layout.slot_path(slot), "log", "-1", "--format=%s", sha)
        text = (proc.stdout or "").strip() if proc.returncode == 0 else ""
        return text or None

    def fetch_upstream(self, remote: str, branch: str, timeout: float) -> str | None:
        """A quiet fetch of the tracking remote into the active checkout's object store (no working file is
        touched). Returns the problem as text, or None."""
        try:
            proc = self.run(["git", *GIT_NO_DETACH, "-C", str(self.layout.junction), "fetch", "--quiet", remote, branch],
                            env=self._env(), timeout=timeout)
        except subprocess.TimeoutExpired:
            return f"git fetch {remote} {branch} timed out after {timeout:g} s"
        except OSError as exc:
            return f"git fetch {remote} {branch} could not start: {exc}"
        if proc.returncode != 0:
            return f"git fetch {remote} {branch} failed: {(proc.stderr or proc.stdout or '').strip()[-300:]}"
        return None

    def upstream(self, remote: str, branch: str) -> dict | None:
        """The tracking ref's tip, its subject, and how many commits the active checkout is behind it."""
        ref = f"{remote}/{branch}"
        tip = self._git(self.layout.junction, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        sha = (tip.stdout or "").strip() if tip.returncode == 0 else ""
        if not sha:
            return None
        subject = self._git(self.layout.junction, "log", "-1", "--format=%s", sha)
        behind = self._git(self.layout.junction, "rev-list", "--count", f"HEAD..{sha}")
        try:
            count = int((behind.stdout or "").strip())
        except ValueError:
            return None
        return {"sha": sha, "subject": (subject.stdout or "").strip(), "behind_count": count}

    def lower_priority(self) -> StepResult:
        """Below-normal priority for this process; on Windows every child inherits it."""
        if os.name == "nt":
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            if not kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS):
                return StepResult(False, f"SetPriorityClass failed (error {ctypes.GetLastError()})")
            return StepResult(True, "below-normal priority")
        try:
            os.nice(10)
        except OSError as exc:
            return StepResult(False, f"os.nice failed: {exc}")
        return StepResult(True, "niceness +10")

    def free_space_gb(self) -> float:
        probe = self.layout.slots_root if self.layout.slots_root.exists() else self.layout.home
        return shutil.disk_usage(probe).free / (1024 ** 3)

    def auto_min_free_gb(self) -> float:
        return self._budget("auto_min_free_gb", AUTO_MIN_FREE_GB)

    def lock_holder(self) -> dict | None:
        """The live update marker (a prepare, switch, adopt or ``hermes update`` is running), else None."""
        from hermes_cli.update_lock import read_live_update, update_marker_path

        return read_live_update(path=update_marker_path(), install_root=self.layout.slots_root)

    def resolve_sha(self, slot: str, to: str | None, remote: str, branch: str) -> str:
        spec = f"{to}^{{commit}}" if to else f"{remote}/{branch}^{{commit}}"
        proc = self._git(self.layout.slot_path(slot), "rev-parse", "--verify", spec)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise JumpRefused(f"cannot resolve {to or f'{remote}/{branch}'} in slot {slot}")
        return proc.stdout.strip()

    def checkout(self, slot: str, sha: str) -> None:
        proc = self._git(self.layout.slot_path(slot), "checkout", "--force", "--detach", sha)
        if proc.returncode != 0:
            raise JumpRefused(f"git checkout {sha} failed: {(proc.stderr or '').strip()[-300:]}")

    def install_python(self, slot: str) -> StepResult:
        """Hermes' own PM path (``venv_sync``) with the slot as project root: the slot gets its own
        ``installs/<key>`` environment, since the key hashes the resolved checkout path. It is told
        which install it takes over from (``--carry-from``, the slot the junction points at), so it
        keeps that install's dependency selection: on 12/3 slot B came up with ``all`` alone, without
        the local STT, kittentts, piper, edge-tts and Anthropic SDK extras slot A runs."""
        return self._run_commands("python_deps", slot)

    def complete_source(self, slot: str, sha: str) -> StepResult:
        launched = self._run_commands("complete_source", slot, sha)
        if not launched.ok:
            return launched
        pending = self._pending_marker(slot)
        if pending is None:
            return StepResult(True, "first launch ok")

        def ready():
            return (not pending.is_file(), f"source-completion-pending still at {pending}")

        ok, line = flu.poll_until(ready, flu.SOURCE_BUDGET_SECONDS, self.sleep, self.now)
        return StepResult(ok, "source completion clear" if ok else f"timed out: {line}")

    def _pending_marker(self, slot: str) -> Path | None:
        try:
            from pm.environments import install_state_dir
        except ImportError:
            return None
        return install_state_dir(self.layout.slot_path(slot)) / "source-completion-pending"

    def install_desktop(self, slot: str) -> StepResult:
        return self._run_commands("desktop", slot)

    def stage_desktop_plugins(self, slot: str) -> StepResult:
        """Seed ``desktop-plugins.next`` from the current folder, then let the NEW slot's code reconcile
        the desktop halves into it. The live ``desktop-plugins`` is never written."""
        staged = self.layout.desktop_plugins_next
        shutil.rmtree(staged, ignore_errors=True)
        current = self.layout.desktop_plugins
        if current.is_dir():
            shutil.copytree(current, staged, symlinks=True)
        else:
            staged.mkdir(parents=True)
        return self._run_commands("stage_plugins", slot)

    def run_check(self, slot: str, name: str) -> StepResult:
        result = self._run_commands(f"check_{name}", slot)
        return result

    # --- switch ------------------------------------------------------------------------

    def running_cards(self):
        return flu.read_running_cards(flu.discover_board_dbs(self.layout.home))

    def pause(self) -> StepResult:
        result = self._run_commands("pause")
        return StepResult(result.ok, "hermes paused" if result.ok else f"hermes pause failed ({result.line})")

    def resume(self) -> StepResult:
        result = self._run_commands("resume")
        return StepResult(result.ok, "hermes resumed" if result.ok else f"hermes resume failed ({result.line})")

    def gateway_pid(self) -> int | None:
        try:
            return flu.read_gateway_pid(self.layout.home / "gateway.lock")
        except (OSError, ValueError):
            return None

    def _pid_alive(self, pid: int | None) -> bool:
        if pid is None:
            return False
        try:
            import psutil
        except ImportError:  # the helper runs on a bare interpreter
            from hermes_cli._early_recovery import _pid_is_running

            return bool(_pid_is_running(pid))
        return psutil.pid_exists(pid)

    def gateway_running(self) -> bool:
        return self._pid_alive(self.gateway_pid())

    def _process_name(self, pid: int) -> str | None:
        """The live name of ``pid`` from the process table, or None when it is not listed."""
        try:
            for info in self._processes():
                if info.get("pid") != pid:
                    continue
                name = str(info.get("name") or "").strip()
                return name or os.path.basename(str(info.get("exe") or "")) or None
        except (JumpRefused, OSError):
            return None
        return None

    def gateway_holders(self) -> list[str]:
        """Who owns the home through ``gateway.lock``: ``pid N name`` from the lock's own record.

        The name is the live process name when the process table lists that pid, else the executable
        from the argv the gateway published in the lock."""
        try:
            record = json.loads((self.layout.home / "gateway.lock").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = None
        label = lock_holder_label(record)
        if label is None:
            return []
        pid = self.gateway_pid()
        name = self._process_name(pid) if pid is not None else None
        return [f"pid {pid} {name}" if name else label]

    def live_sessions(self) -> list[str]:
        """The live work of the running gateway (turns, cron jobs, delegations), one line each, from
        ``<home>/gateway_state.json``: the record ``hermes gateway stop`` reads when its control socket does
        not answer. Empty when no gateway runs, the record is older than 120 s, or it names another pid."""
        try:
            record = json.loads((self.layout.home / "gateway_state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(record, dict):
            return []
        pid = self.gateway_pid()
        if pid is None or record.get("pid") != pid or not self._pid_alive(pid):
            return []
        try:
            stamped = datetime.fromisoformat(str(record.get("updated_at")))
            if stamped.tzinfo is None:
                stamped = stamped.replace(tzinfo=UTC)
        except ValueError:
            return []
        if (datetime.now(UTC) - stamped).total_seconds() > LIVE_STATE_TTL_SECONDS:
            return []
        units = [u for u in (record.get("active_work") or []) if isinstance(u, dict)]
        lines = [_describe_unit(u) for u in units]
        try:
            agents = max(0, int(record.get("active_agents") or 0))
        except (TypeError, ValueError):
            agents = 0
        if agents > len(units):
            lines.append(f"{agents - len(units)} active agent run(s) the gateway does not name")
        return lines

    def stop_gateway(self, interrupt: bool = False) -> StepResult:
        pid = self.gateway_pid()
        if not self._pid_alive(pid):
            return StepResult(True, "gateway was not running")
        stopped = self._run_commands("gateway_stop_now" if interrupt else "gateway_stop")
        if not stopped.ok:
            return StepResult(False, f"gateway stop failed: {stopped.line}")

        def gone():
            return (not self._pid_alive(pid), f"gateway pid {pid} still alive")

        ok, line = flu.poll_until(gone, self._budget("stop_seconds", STOP_BUDGET_SECONDS), self.sleep, self.now)
        return StepResult(ok, f"gateway stopped (pid {pid})" if ok else line)

    def start_gateway(self) -> StepResult:
        override = (self.config.get("commands") or {}).get("gateway_start")
        if override:
            argv, cwd = self.commands("gateway_start")[0]
        else:
            try:
                self.require_home_launcher()
            except JumpRefused as exc:
                return StepResult(False, f"gateway start: {exc}")
            vbs = self.layout.helper_root / "gateway-start.vbs"
            vbs.parent.mkdir(parents=True, exist_ok=True)
            if not vbs.is_file() or vbs.read_text(encoding="utf-8") != GATEWAY_START_VBS:
                vbs.write_text(GATEWAY_START_VBS, encoding="utf-8", newline="\r\n")
            argv, cwd = flu.gateway_restart_argv(vbs), str(self.layout.home)
        flags = (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
        self.popen(argv, cwd=cwd, env=self._env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, **({"creationflags": flags} if flags else {}))
        return StepResult(True, "gateway start launched")

    def health_url(self) -> str:
        return self.config.get("health_url") or flu.RealLiveUpdateIO(self.layout.junction, self.layout.home).health_url()

    def prove_gateway(self, old_pid: int | None, sha: str) -> StepResult:
        """A new pid answers /health 200, and the folder it starts from holds ``sha``."""
        url = self.health_url()

        def ready():
            code = flu.health_status(url)
            pid = self.gateway_pid()
            if code != 200:
                return (False, f"gateway /health is {code}, want 200")
            if pid is None or pid == old_pid or not self._pid_alive(pid):
                return (False, "gateway.lock pid did not change to a live process")
            head = self.head_of(self.layout.junction)
            if head != sha:
                return (False, f"hermes-agent holds {head}, want {sha}")
            return (True, f"gateway health 200 pid {pid} sha {sha[:12]}")

        # A cold gateway start is the restart CLI plus every profile's boot before /health answers:
        # about 118 s on the GM's 21-profile home (12/3), past the 90 s health budget alone. A slow
        # boot is not a failure, so the proof (and the rollback's, which reuses it) gets both budgets.
        default = flu.BOOT_BUDGET_SECONDS + flu.HEALTH_BUDGET_SECONDS
        ok, line = flu.poll_until(ready, self._budget("health_seconds", default), self.sleep, self.now)
        return StepResult(ok, line if ok else f"gateway proof failed: {line}")

    # --- desktop-plugins and Desktop ---------------------------------------------------

    def swap_desktop_plugins(self, kind: str) -> bool:
        cur, nxt, prev = self.layout.desktop_plugins, self.layout.desktop_plugins_next, self.layout.desktop_plugins_prev
        if nxt.is_dir():
            if prev.exists():
                shutil.rmtree(prev)
            had_cur = cur.exists()
            if had_cur:
                self.rename(cur, prev)
            self.rename(nxt, cur)
            self._swap = ("next", had_cur)
            return True
        if kind == "back" and prev.is_dir():
            self._toggle_prev()
            self._swap = ("prev", True)
            return True
        return False

    def _toggle_prev(self) -> None:
        cur, prev = self.layout.desktop_plugins, self.layout.desktop_plugins_prev
        tmp = cur.with_name(cur.name + ".swap")
        had_cur = cur.exists()
        if had_cur:
            self.rename(cur, tmp)
        self.rename(prev, cur)
        if had_cur:
            self.rename(tmp, prev)

    def restore_desktop_plugins(self) -> None:
        if self._swap is None:
            return
        mode, had_cur = self._swap
        cur, nxt, prev = self.layout.desktop_plugins, self.layout.desktop_plugins_next, self.layout.desktop_plugins_prev
        if mode == "next":
            self.rename(cur, nxt)
            if had_cur:
                self.rename(prev, cur)
        else:
            self._toggle_prev()
        self._swap = None

    def write_restart_pending(self, payload: dict) -> None:
        atomic_write_json(self.layout.restart_pending_path, payload)

    def clear_restart_pending(self) -> None:
        self.layout.restart_pending_path.unlink(missing_ok=True)

    def _processes(self):
        try:
            import psutil
        except ImportError:  # the helper runs on a bare interpreter: ask Windows instead
            yield from self._cim_processes()
            return
        for proc in psutil.process_iter(["pid", "name", "exe", "cwd", "cmdline"]):
            yield proc.info

    def _cim_processes(self):
        """Image path and command line of every process (no working folder: a shell parked inside a
        folder still makes the rename itself fail, which leaves everything unchanged)."""
        script = (
            "Get-CimInstance Win32_Process | Select-Object ProcessId,Name,ExecutablePath,CommandLine "
            "| ConvertTo-Json -Compress"
        )
        proc = self.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script])
        if proc.returncode != 0 or not (proc.stdout or "").strip():
            raise JumpRefused(f"cannot list processes: {(proc.stderr or '').strip()[-200:]}")
        rows = json.loads(proc.stdout)
        for row in rows if isinstance(rows, list) else [rows]:
            yield {"pid": row.get("ProcessId"), "name": row.get("Name"), "exe": row.get("ExecutablePath"),
                   "cwd": None, "cmdline": [row.get("CommandLine") or ""]}

    def _desktop_processes(self):
        home = os.path.normcase(str(self.layout.home))
        for info in self._processes():
            exe = os.path.normcase(str(info.get("exe") or ""))
            if os.path.basename(exe) == "hermes.exe" and "win-unpacked" in exe and exe.startswith(home):
                yield info

    def desktop_running(self) -> bool:
        return next(self._desktop_processes(), None) is not None

    def desktop_holders(self) -> list[str]:
        """The Desktop processes running out of this home: ``pid N Hermes.exe`` each."""
        return [f"pid {info.get('pid')} {info.get('name') or 'Hermes.exe'}" for info in self._desktop_processes()]

    def tracking(self, path: Path) -> tuple[str, str] | None:
        """The remote and branch the checkout at ``path`` tracks, or None when it tracks nothing."""
        result = self._git(path, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
        text = (result.stdout or "").strip() if result.returncode == 0 else ""
        remote, _, branch = text.partition("/")
        return (remote, branch) if remote and branch else None

    def processes_inside(self, path: Path) -> list[str]:
        """Processes whose image, working folder or arguments sit inside ``path`` (not this one)."""
        base = os.path.normcase(str(path))
        found = []
        for info in self._processes():
            if info.get("pid") == os.getpid():
                continue
            fields = [info.get("exe"), info.get("cwd"), *(info.get("cmdline") or [])]
            if any(f and os.path.normcase(str(f)).startswith(base) for f in fields):
                found.append(f"pid {info.get('pid')} {info.get('name')}")
        return found

    def wait_until_nothing_inside(self, path: Path, seconds: float) -> bool:
        deadline = time.monotonic() + max(seconds, 0)
        while True:
            if not self.processes_inside(path):
                return True
            if time.monotonic() >= deadline:
                return False
            self.sleep(1.0)

    def wait_for_pid_exit(self, pid: int, seconds: float) -> bool:
        """Wait for exactly this process to exit; True when it has (or was already gone)."""
        if os.name == "nt":
            import _winapi

            try:
                handle = _winapi.OpenProcess(_SYNCHRONIZE, False, pid)
            except OSError as exc:
                if getattr(exc, "winerror", None) == _ERROR_INVALID_PARAMETER:
                    return True
                raise JumpRefused(f"cannot watch process {pid}: {exc}") from exc
            try:
                return _winapi.WaitForSingleObject(handle, int(max(seconds, 0) * 1000)) == _winapi.WAIT_OBJECT_0
            finally:
                _winapi.CloseHandle(handle)
        deadline = time.monotonic() + max(seconds, 0)
        while True:
            try:
                os.kill(pid, 0)
            except OSError:
                return True
            if time.monotonic() >= deadline:
                return False
            self.sleep(0.5)

    def relaunch_desktop(self, slot: str) -> StepResult:
        exe = self.layout.junction / "apps" / "desktop" / "release" / "win-unpacked" / "Hermes.exe"
        if not exe.is_file():
            return StepResult(False, f"desktop relaunch skipped: {exe} does not exist")
        budget = self._budget("desktop_wait_seconds", 900)

        def gone():
            return (not self.desktop_running(), "Hermes Desktop still running")

        ok, line = flu.poll_until(gone, budget, self.sleep, self.now)
        if not ok:
            return StepResult(False, f"desktop relaunch skipped: {line} after {budget:.0f}s; restart it yourself")
        flags = (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
        try:
            self.popen([str(exe)], cwd=str(exe.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, **({"creationflags": flags} if flags else {}))
        except OSError as exc:
            return StepResult(False, f"desktop relaunch failed: {exc}; the switch itself is done, start it yourself")
        return StepResult(True, f"Hermes Desktop launched from slot {slot}")

    # --- adopt -------------------------------------------------------------------------

    def env_keys(self, old_root: Path, new_root: Path) -> tuple[str, str]:
        return install_key(old_root), install_key(new_root)

    def seed_env(self, keys: tuple[str, str]) -> StepResult:
        """``installs/<new key>`` becomes a junction to ``installs/<old key>``: the slot starts on the
        environment the live folder already had, nothing is copied, and the old state stays where it is.
        (PM refuses a facts.json whose environment lies outside its own key folder, so copying facts.json
        alone would not start.)"""
        old_key, new_key = keys
        installs = self.layout.home / "installs"
        old_dir, new_dir = installs / old_key, installs / new_key
        if not old_dir.is_dir():
            return StepResult(True, f"no installs/{old_key} to seed from; the first launch builds the environment")
        if is_link(new_dir):
            if same_path(os.path.realpath(new_dir), old_dir):
                return StepResult(True, f"installs/{new_key} already seeded")
            return StepResult(False, f"installs/{new_key} is a junction to somewhere else")
        if new_dir.exists():
            return StepResult(False, f"installs/{new_key} already exists; refusing to overwrite it")
        make_junction(new_dir, old_dir)
        return StepResult(True, f"installs/{new_key} -> installs/{old_key}")

    def unseed_env(self, keys: tuple[str, str]) -> None:
        new_dir = self.layout.home / "installs" / keys[1]
        if is_link(new_dir):
            remove_junction(new_dir)

    def repair_worktrees(self, repo: Path) -> StepResult:
        """Make every worktree that still exists on disk name this checkout's REAL ``.git/worktrees/<id>``.

        ``git worktree repair`` runs first for what git itself can fix. It leaves a worktree alone when its
        ``.git`` file still resolves, and a path spelled through the ``hermes-agent`` junction resolves today
        and would dangle the day the junction points at the other slot. So each pointer that is not the real
        path is rewritten in git's own format (``gitdir: <path>``)."""
        proc = self._git(repo, "worktree", "repair")
        admin_root = Path(repo) / ".git" / "worktrees"
        if not admin_root.is_dir():
            return StepResult(True, "no registered worktrees")
        good = rewritten = missing = 0
        for admin in sorted(p for p in admin_root.iterdir() if p.is_dir()):
            try:
                dotgit = Path((admin / "gitdir").read_text(encoding="utf-8").strip())
            except OSError:
                missing += 1
                continue
            if not dotgit.is_file():
                missing += 1
                continue
            real = Path(os.path.realpath(admin))
            pointer = dotgit.read_text(encoding="utf-8").strip().removeprefix("gitdir:").strip()
            if same_path(pointer, real):
                good += 1
                continue
            tmp = dotgit.with_name(".git.jump-tmp")
            tmp.write_text(f"gitdir: {real.as_posix()}\n", encoding="utf-8")
            os.replace(tmp, dotgit)
            rewritten += 1
            if not same_path(dotgit.read_text(encoding="utf-8").strip().removeprefix("gitdir:").strip(), real):
                return StepResult(False, f"worktree {admin.name} still points elsewhere after the rewrite")
        suffix = f" (git exit {proc.returncode})" if proc.returncode != 0 else ""
        return StepResult(
            True,
            f"{good + rewritten} worktree(s) point at {repo} ({rewritten} rewritten), {missing} missing on disk{suffix}",
        )


__all__ = ["SLOT_NAMES", "RealJumpIO", "install_key"]
