"""Hyperdrive Jump (J1): update Hermes without touching the copy that is running.

Two full checkouts live side by side as ``<home>/slots/A`` and ``<home>/slots/B``. ``<home>/hermes-agent``
is a directory junction to the active one, so every path that names ``hermes-agent`` (the launchers,
``restart-gateway.vbs``) keeps working. ``prepare`` builds the next version in the INACTIVE slot only.
``switch`` re-points the junction in a short window with the gateway stopped; ``back`` re-points it to the
slot that last ran. Nothing the running Hermes uses is written by an update.

This module is stdlib-only logic. Every side effect sits behind the ``io`` object, as in
``force_live_update``: tests pass a fake, ``jump_io.RealJumpIO`` is the live adapter.

``switch`` and ``back`` run from a helper copied to ``<home>/slots/.jump/<digest>/`` so the process that
re-points the junction holds no file in either slot.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from hermes_cli import force_live_update as flu

SLOT_NAMES = ("A", "B")
HISTORY_LIMIT = 10
STATUS_HISTORY = 5
STATE_VERSION = 1
DEFAULT_REMOTE = "origin"
DEFAULT_BRANCH = "force/carry"
CHECK_NAMES = ("version", "plugins", "gateway_import")
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
#: Files the helper needs, copied beside a stub ``hermes_cli`` package. ``_early_recovery`` is the
#: pid probe ``update_lock`` calls: without it every marker owner would read as dead.
HELPER_FILES = ("jump.py", "jump_io.py", "force_live_update.py", "update_lock.py", "_early_recovery.py")
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_REFUSED = 2
DEFAULT_DESKTOP_WAIT = 600.0
EXIT_ROLLED_BACK = 4
EXIT_RESUME_FAILED = 5
EXIT_ROLLBACK_FAILED = 6
#: ``prepare --auto`` refuses to build when the slots volume has less free space than this (GB).
AUTO_MIN_FREE_GB = 15


class JumpRefused(Exception):
    """A precondition failed. Nothing was changed."""


def _read_json_quiet(path: Path) -> dict:
    """A JSON file as a dict, or {} — the layout probe must never raise (the switch helper reads it)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass(frozen=True)
class Layout:
    """Where a home's builds and its switch link live.

    ``Layout(home)`` is today's layout (``<home>\\slots\\A|B`` and ``<home>\\hermes-agent``). A home whose
    builds live elsewhere names them in its own bookkeeping: ``state.json`` first (``slots.<L>.path`` and
    ``junction``), then ``jump-config.json`` (``layout.slots`` and ``layout.junction``) as the seed. Use
    :meth:`for_home` to read them; the two override fields are then carried into every path answer.
    """

    home: Path
    slot_paths: tuple[tuple[str, Path], ...] = ()
    junction_path: Path | None = None

    @classmethod
    def for_home(cls, home: str | Path) -> Layout:
        home = Path(home)
        slots: dict[str, Path] = {}
        junction: Path | None = None
        for name, value in (_read_json_quiet(home / "slots" / "state.json").get("slots") or {}).items():
            if name in SLOT_NAMES and isinstance(value, dict) and value.get("path"):
                slots.setdefault(name, Path(str(value["path"])))
        state = _read_json_quiet(home / "slots" / "state.json")
        if state.get("junction"):
            junction = Path(str(state["junction"]))
        layout_cfg = _read_json_quiet(home / "slots" / "jump-config.json").get("layout") or {}
        for name, value in (layout_cfg.get("slots") or {}).items():
            if name in SLOT_NAMES and value:
                slots.setdefault(name, Path(str(value)))
        if junction is None and layout_cfg.get("junction"):
            junction = Path(str(layout_cfg["junction"]))
        if not slots and junction is None:
            return cls(home)
        return cls(home, tuple(sorted(slots.items())), junction)

    def with_state(self, state: dict) -> Layout:
        """The same layout, with the state's own per-slot paths and junction applied (state wins)."""
        slots = dict(self.slot_paths)
        for name, record in (state.get("slots") or {}).items():
            if name in SLOT_NAMES and isinstance(record, dict) and record.get("path"):
                slots[name] = Path(str(record["path"]))
        junction = Path(str(state["junction"])) if state.get("junction") else self.junction_path
        if slots == dict(self.slot_paths) and junction == self.junction_path:
            return self
        return Layout(self.home, tuple(sorted(slots.items())), junction)

    @property
    def slots_root(self) -> Path:
        return self.home / "slots"

    @property
    def junction(self) -> Path:
        return self.junction_path or (self.home / "hermes-agent")

    @property
    def state_path(self) -> Path:
        return self.slots_root / "state.json"

    @property
    def config_path(self) -> Path:
        return self.slots_root / "jump-config.json"

    @property
    def active_slot_file(self) -> Path:
        return self.slots_root / "ACTIVE_SLOT"

    @property
    def publish_log_path(self) -> Path:
        return self.slots_root / "publish.log"

    @property
    def helper_root(self) -> Path:
        return self.slots_root / ".jump"

    @property
    def restart_pending_path(self) -> Path:
        return self.slots_root / "restart-pending.json"

    @property
    def pending_switch_path(self) -> Path:
        return self.slots_root / "pending-switch.json"

    @property
    def switch_log_path(self) -> Path:
        return self.slots_root / "switch.log"

    @property
    def last_switch_path(self) -> Path:
        return self.slots_root / "last-switch.json"

    @property
    def desktop_plugins(self) -> Path:
        return self.home / "desktop-plugins"

    @property
    def desktop_plugins_next(self) -> Path:
        return self.home / "desktop-plugins.next"

    @property
    def desktop_plugins_prev(self) -> Path:
        return self.home / "desktop-plugins.prev"

    def slot_path(self, slot: str) -> Path:
        if slot not in SLOT_NAMES:
            raise ValueError(f"unknown slot {slot!r}")
        for name, path in self.slot_paths:
            if name == slot:
                return Path(path)
        return self.slots_root / slot


@dataclass
class JumpOutcome:
    exit_code: int
    summary: str
    notes: list[str] = field(default_factory=list)
    rolled_back: bool = False
    from_sha: str = ""
    to_sha: str = ""
    #: Desktop was told to close and did, so it has to come back even though nothing switched.
    desktop_closed: bool = False


def other(slot: str) -> str:
    return "B" if slot == "A" else "A"


# --- links ---------------------------------------------------------------------------------


def is_link(path: Path) -> bool:
    """A symlink or a Windows junction (``os.path.isjunction`` only exists from Python 3.12)."""
    path = Path(path)
    if os.path.islink(path):
        return True
    if os.name != "nt":
        return False
    try:
        return path.lstat().st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    except (OSError, AttributeError):
        return False


def make_junction(link: Path, target: Path) -> None:
    """``mklink /J``: a directory junction needs no admin. A symlink stands in off Windows."""
    link, target = Path(link), Path(target)
    if not target.is_dir():
        raise OSError(f"junction target is not a folder: {target}")
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def remove_junction(link: Path) -> None:
    """Remove the link only, never the folder it points at. Refuses a real folder."""
    link = Path(link)
    if not is_link(link):
        raise OSError(f"refusing to remove {link}: it is not a junction")
    if os.name == "nt":
        os.rmdir(link)
    else:
        os.unlink(link)


def _plain(path: str | Path) -> str:
    text = str(path)
    text = text.removeprefix("\\\\?\\")
    return os.path.normcase(os.path.normpath(text))


def same_path(a: str | Path, b: str | Path) -> bool:
    return _plain(a) == _plain(b)


# --- state ---------------------------------------------------------------------------------


def _empty_slot() -> dict:
    return {"sha": None, "prepared_at": None, "ready": False, "checks": {}, "last_ran_sha": None, "path": None}


def new_state(active: str, *, active_sha: str, now: str, remote: str = DEFAULT_REMOTE,
              branch: str = DEFAULT_BRANCH, layout: Layout | None = None) -> dict:
    """The state of a fresh pair of slots: the active one holds ``active_sha``, the other is empty."""
    slots = {name: _empty_slot() for name in SLOT_NAMES}
    slots[active].update({"sha": active_sha, "prepared_at": now, "ready": True, "last_ran_sha": active_sha})
    for name in SLOT_NAMES:
        if layout is not None:
            slots[name]["path"] = str(layout.slot_path(name))
    state = {
        "schemaVersion": STATE_VERSION,
        "active": active,
        "remote": remote,
        "branch": branch,
        "slots": slots,
        "history": [],
    }
    if layout is not None:
        state["junction"] = str(layout.junction)
    return state


def load_state(layout: Layout) -> dict:
    try:
        raw = layout.state_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise JumpRefused(f"no slot state at {layout.state_path}: this install has no slots yet (J3 adopt)") from None
    except OSError as exc:
        raise JumpRefused(f"cannot read {layout.state_path}: {exc}") from exc
    try:
        state = json.loads(raw)
    except ValueError as exc:
        raise JumpRefused(f"{layout.state_path} is not valid JSON: {exc}") from exc
    if not isinstance(state, dict) or state.get("active") not in SLOT_NAMES or not isinstance(state.get("slots"), dict):
        raise JumpRefused(f"{layout.state_path} is malformed (need active A|B and a slots map)")
    for name in SLOT_NAMES:
        state["slots"].setdefault(name, _empty_slot())
        for key, value in _empty_slot().items():
            state["slots"][name].setdefault(key, value)
        if not state["slots"][name].get("path"):
            state["slots"][name]["path"] = str(layout.slot_path(name))
    state.setdefault("junction", str(layout.junction))
    state.setdefault("history", [])
    state.setdefault("remote", DEFAULT_REMOTE)
    state.setdefault("branch", DEFAULT_BRANCH)
    return state


def atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


#: Keys a run may hang on the in-memory state for its own reporting; never written to state.json.
TRANSIENT_STATE_KEYS = ("recovery_notes",)


def save_state(layout: Layout, state: dict) -> None:
    state["history"] = list(state.get("history", []))[-HISTORY_LIMIT:]
    atomic_write_json(layout.state_path, {k: v for k, v in state.items() if k not in TRANSIENT_STATE_KEYS})


def stamp(io) -> str:
    return io.now().isoformat(timespec="seconds")


def read_active_file(layout: Layout) -> str | None:
    try:
        return layout.active_slot_file.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def write_active_file(layout: Layout, slot: str) -> None:
    layout.slots_root.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="ACTIVE_SLOT.", suffix=".tmp", dir=str(layout.slots_root))
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(slot + "\n")
    os.replace(tmp, layout.active_slot_file)


def write_pending_switch(layout: Layout, record: dict) -> None:
    """Journal a switch's intent before the junction moves, so a kill mid-swap can be finished (or undone)
    by the next run instead of leaving ``state.json`` and the link disagreeing forever."""
    atomic_write_json(layout.pending_switch_path, record)


def read_pending_switch(layout: Layout) -> dict | None:
    path = layout.pending_switch_path
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise JumpRefused(f"cannot read {path}: {exc}") from exc
    try:
        record = json.loads(raw)
    except ValueError as exc:
        raise JumpRefused(
            f"{path} is not valid JSON ({exc}); check {layout.junction} by hand, then delete it") from exc
    if (not isinstance(record, dict) or record.get("active") not in SLOT_NAMES
            or record.get("target") not in SLOT_NAMES):
        raise JumpRefused(
            f"{path} is malformed (need a switch from A|B to A|B); check {layout.junction} by hand, then delete it")
    return record


def clear_pending_switch(layout: Layout) -> None:
    with contextlib.suppress(OSError):
        layout.pending_switch_path.unlink()


def commit_active(layout: Layout, state: dict, slot: str) -> None:
    """Point the record at ``slot``: ``state.json`` first (temp + rename), then its ``ACTIVE_SLOT`` mirror.
    Called only once the junction has already moved, so the record never claims a slot the link is not on."""
    state["active"] = slot
    save_state(layout, state)
    write_active_file(layout, slot)


def reconcile(io, layout: Layout, state: dict, *, repair: bool = True) -> list[str]:
    """Make the record agree with the junction, and the ``ACTIVE_SLOT`` mirror agree with the record.

    A switch moves the link and only then commits ``state.json``, so a kill (or a locked file) in that
    window leaves the link on the new slot and the record on the old one. The junction is the truth: it
    is a single directory entry, so it cannot be left half written. The journal says which slot a
    half-finished switch was moving to, so a link found on neither end refuses instead of guessing.
    Returns the notes for a repair; with ``repair=False`` (plans, dry runs) it only refuses.
    """
    linked = io.junction_target()
    live = next((name for name in SLOT_NAMES if linked is not None and same_path(linked, layout.slot_path(name))), None)
    if live is None:
        return []  # require_agreement names the junction problem
    pending = read_pending_switch(layout)
    if pending is not None and live not in (pending["active"], pending["target"]):
        raise JumpRefused(
            f"{layout.pending_switch_path} records a switch {pending['active']} -> {pending['target']}, but "
            f"{layout.junction} points at {linked}; refusing to guess")
    if not repair:
        return []
    notes: list[str] = []
    was = state["active"]
    if live != was:
        state["active"] = live
        if pending is not None and live == pending["target"] and pending.get("from_sha"):
            state["slots"][pending["active"]]["last_ran_sha"] = pending["from_sha"]
        state["last_recovery"] = {"at": stamp(io), "slot": live, "was": was, "junction": str(linked)}
        save_state(layout, state)
        notes.append(f"recovered: state.json said {was}, {layout.junction.name} points at slot {live}; recorded {live}")
        append_publish_log(layout, io, {"step": "recover", "slot": live, "previous": was,
                                        "junction": str(linked), "outcome": "recovered"})
    recorded = read_active_file(layout)
    if recorded != state["active"]:
        write_active_file(layout, state["active"])
        notes.append(f"repaired ACTIVE_SLOT: it said {recorded}, state.json says {state['active']}")
    if pending is not None:
        clear_pending_switch(layout)
    return notes


def append_publish_log(layout: Layout, io, entry: dict) -> None:
    """One JSON line per prepare, switch, back, adopt and refusal worth remembering. Never raises."""
    line = json.dumps({"at_utc": io.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z"), **entry}, sort_keys=True)
    with contextlib.suppress(OSError):
        layout.slots_root.mkdir(parents=True, exist_ok=True)
        with open(layout.publish_log_path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")


def require_agreement(io, layout: Layout, state: dict, *, repair: bool = True) -> str:
    """The live slot is the junction's target, and ``state.json``/``ACTIVE_SLOT`` must agree with it.
    A disagreement is a half move (a kill between the link swap and the state commit, or a hand edit):
    :func:`reconcile` records what the junction says, and only when it cannot (no slot, or a journal
    that matches neither end) does every step refuse, as Publish-Comms does."""
    active = state["active"]
    linked = io.junction_target()
    if linked is None:
        raise JumpRefused(f"{layout.junction} is missing or not a junction; refusing to guess the live slot")
    live = next((name for name in SLOT_NAMES if same_path(linked, layout.slot_path(name))), None)
    if live is None:
        raise JumpRefused(f"{layout.junction} points at {linked}, which is not one of the slots; refusing")
    state["recovery_notes"] = reconcile(io, layout, state, repair=repair)
    active = state["active"]
    recorded = read_active_file(layout)
    if live != active or recorded != active:
        raise JumpRefused(
            f"state.json says {active}, ACTIVE_SLOT says {recorded}, hermes-agent points at slot {live}; "
            "refusing until they agree"
        )
    return active


# --- prepare -------------------------------------------------------------------------------


def run_prepare(io, layout: Layout, *, to: str | None = None, skip_desktop: bool = False,
                by: str = "") -> JumpOutcome:
    """Build the next version in the inactive slot. Never writes the active slot; never stops
    the gateway or Desktop. Holds the update lock throughout."""
    try:
        lock = io.lock()
        with lock:
            return _prepare_locked(io, layout, to=to, skip_desktop=skip_desktop, by=by)
    except JumpRefused as exc:
        return JumpOutcome(EXIT_REFUSED, f"jump prepare refused: {exc}")


def _restart_guard(io, layout: Layout, slot: str, notes: list[str]) -> None:
    """Refuse while Desktop still runs the slot a prepare would rebuild; clear a marker no Desktop backs."""
    if not layout.restart_pending_path.is_file():
        return
    if io.desktop_running():
        raise JumpRefused(
            f"Desktop is still running from slot {slot}, the slot this would rebuild "
            "(a switch finished without restarting it); restart Desktop, then prepare"
        )
    io.clear_restart_pending()
    notes.append("cleared a stale restart marker (no Desktop is running)")


def _prepare_locked(io, layout: Layout, *, to: str | None, skip_desktop: bool, by: str = "") -> JumpOutcome:
    state = load_state(layout)
    layout = layout.with_state(state)
    active = require_agreement(io, layout, state)
    slot = other(active)

    notes: list[str] = []
    _restart_guard(io, layout, slot, notes)
    prior = state["slots"][slot]
    record = _empty_slot()
    record["last_ran_sha"] = prior.get("last_ran_sha")
    record["state"] = "preparing"
    record["started_at"] = stamp(io)
    state["slots"][slot] = record
    save_state(layout, state)

    sha = ""
    checks: dict[str, dict] = {}
    desktop = {"packed": False, "skipped": bool(skip_desktop), "plugins_staged": False}
    failure: str | None = None

    def progress(label: str) -> None:
        """What status shows as the running step."""
        record["step"] = label
        state["slots"][slot] = record
        save_state(layout, state)

    try:
        progress("fetching")
        io.ensure_slot(slot)
        io.fetch(slot, state["remote"], state["branch"])
        sha = io.resolve_sha(slot, to, state["remote"], state["branch"])
        notes.append(f"slot {slot} -> {sha}")
        progress("checking out")
        io.checkout(slot, sha)
        for label, step in (
            ("python deps", lambda: io.install_python(slot)),
            ("first launch", lambda: io.complete_source(slot, sha)),
        ):
            progress({"python deps": "installing Python dependencies", "first launch": "first launch"}[label])
            result = step()
            notes.append(f"{label}: {result.line}")
            if not result.ok:
                raise JumpRefused(f"{label} failed: {result.line}")
        if skip_desktop:
            notes.append("desktop pack skipped (--skip-desktop)")
        else:
            progress("packing Desktop")
            packed = io.install_desktop(slot)
            notes.append(f"desktop: {packed.line}")
            if not packed.ok:
                raise JumpRefused(f"desktop pack failed: {packed.line}")
            desktop["packed"] = True
        progress("staging Desktop plugins")
        staged = io.stage_desktop_plugins(slot)
        notes.append(f"desktop plugins: {staged.line}")
        if not staged.ok:
            raise JumpRefused(f"desktop plugin staging failed: {staged.line}")
        desktop["plugins_staged"] = True
        progress("running checks")
        for name in CHECK_NAMES:
            result = io.run_check(slot, name)
            checks[name] = {"ok": result.ok, "detail": result.line}
            notes.append(f"check {name}: {'ok' if result.ok else 'FAILED'} {result.line}")
    except JumpRefused as exc:
        failure = str(exc)
    except Exception as exc:
        failure = f"{type(exc).__name__}: {exc}"

    ready = failure is None and bool(checks) and all(c["ok"] for c in checks.values())
    if failure is None and not ready:
        failure = "checks failed: " + ", ".join(n for n, c in checks.items() if not c["ok"])
    state = load_state(layout)
    state["slots"][slot] = {
        "sha": sha or None,
        "prepared_at": stamp(io),
        "ready": ready,
        "checks": checks,
        "desktop": desktop,
        "last_ran_sha": prior.get("last_ran_sha"),
        **({"error": failure} if failure else {}),
    }
    if not ready:
        state["last_failure"] = {"at": stamp(io), "kind": "prepare", "error": failure}
    elif (state.get("last_failure") or {}).get("kind") == "prepare":
        state.pop("last_failure")
    save_state(layout, state)
    append_publish_log(layout, io, {
        "step": "prepare", "slot": slot, "sha": sha or None, "skip_desktop": bool(skip_desktop),
        "outcome": "ready" if ready else "failed", **({"error": failure} if failure else {}),
        **({"by": by} if by else {}),
    })
    if not ready:
        return JumpOutcome(EXIT_FAILED, f"jump prepare FAILED slot {slot}: {failure}", notes, to_sha=sha)
    return JumpOutcome(EXIT_OK, f"jump prepare ok slot {slot} sha={sha}", notes, to_sha=sha)


# --- prepare --auto ------------------------------------------------------------------------


def run_auto(io, layout: Layout) -> JumpOutcome:
    """Build the spare slot from the freshly fetched tip of the tracked branch, for a caller with no human in
    the loop (the carry-sync workflow). Never switches, never touches the active slot or the gateway (the
    fetch goes into the spare's own repository), and runs at below-normal priority."""
    priority = io.lower_priority()
    if not priority.ok:
        print(f"warning: could not lower the process priority: {priority.line}", file=sys.stderr)
    sha = ""

    def finish(outcome: JumpOutcome, name: str) -> JumpOutcome:
        append_publish_log(layout, io, {
            "step": "auto", "by": "auto", "outcome": name, "sha": sha or None, "summary": outcome.summary,
        })
        return outcome

    def refused(reason: str) -> JumpOutcome:
        return finish(JumpOutcome(EXIT_REFUSED, f"jump prepare --auto refused: {reason}"), "refused")

    try:
        state = load_state(layout)
        layout = layout.with_state(state)
        active = require_agreement(io, layout, state)
        spare = other(active)
        free, floor = io.free_space_gb(), io.auto_min_free_gb()
        if free < floor:
            raise JumpRefused(f"free disk on the slots volume is {free:.1f} GB, under the {floor:g} GB floor")
        remote, branch = state["remote"], state["branch"]
        with io.lock():
            _restart_guard(io, layout, spare, [])
            io.ensure_slot(spare)
            io.fetch(spare, remote, branch, timeout=FETCH_TIMEOUT_SECONDS)
            sha = io.resolve_sha(spare, None, remote, branch)
            record = state["slots"][spare]
            checks = record.get("checks") or {}
            if sha == state["slots"][active].get("sha"):
                return finish(JumpOutcome(
                    EXIT_OK, f"jump prepare --auto: nothing to do, the active slot already runs {sha[:12]}",
                    to_sha=sha), "nothing-to-do")
            if (record.get("sha") == sha and record.get("ready") and checks
                    and all(c.get("ok") for c in checks.values()) and io.slot_head(spare) == sha):
                return finish(JumpOutcome(
                    EXIT_OK, f"jump prepare --auto: nothing to do, slot {spare} already holds {sha[:12]} with checks ok",
                    to_sha=sha), "nothing-to-do")
            outcome = _prepare_locked(io, layout, to=sha, skip_desktop=False, by="auto")
    except JumpRefused as exc:
        return refused(str(exc))
    if outcome.exit_code == EXIT_OK:
        return finish(JumpOutcome(
            EXIT_OK, f"jump prepare --auto: prepared slot {spare} sha={sha}", outcome.notes, to_sha=sha), "prepared")
    return finish(outcome, "failed")


# --- switch / back -------------------------------------------------------------------------


def _check_switchable(io, layout: Layout, state: dict, kind: str, *, repair: bool = True) -> tuple[str, str]:
    active = require_agreement(io, layout, state, repair=repair)
    target = other(active)
    record = state["slots"][target]
    sha = record.get("sha")
    if not sha:
        raise JumpRefused(f"slot {target} holds no prepared version")
    if not record.get("ready"):
        failed = [n for n, c in (record.get("checks") or {}).items() if not c.get("ok")]
        why = f" (failed: {', '.join(failed)})" if failed else ""
        raise JumpRefused(f"slot {target} is not prepared{why}")
    head = io.slot_head(target)
    if head != sha:
        raise JumpRefused(f"slot {target} holds {head}, state recorded {sha}")
    if kind == "back":
        ran = record.get("last_ran_sha")
        if not ran:
            raise JumpRefused(f"slot {target} never ran here, so there is nothing to go back to")
        if ran != sha:
            raise JumpRefused(
                f"slot {target} no longer holds the version it last ran ({ran[:12]}); it was re-prepared as {sha[:12]}"
            )
    elif sha == state["slots"][active].get("sha"):
        raise JumpRefused(f"both slots hold {sha[:12]}: nothing to switch to")
    return active, target


def run_switch(io, layout: Layout, *, kind: str = "switch", now: bool = False,
               relaunch_desktop: bool = False, by: str = "", desktop_pid: int | None = None,
               desktop_wait: float = DEFAULT_DESKTOP_WAIT, accepted=None) -> JumpOutcome:
    """Re-point ``hermes-agent`` to the other slot. ``kind`` is ``switch`` or ``back``. Runs in the helper.

    ``accepted`` is called once, after every precheck passed and before anything waits or changes: the caller
    (Desktop) reads it as "go ahead and close". With ``desktop_pid`` the switch then waits for that process
    to exit, for at most ``desktop_wait`` seconds.
    """
    try:
        lock = io.lock()
        with lock:
            return _switch_locked(io, layout, kind=kind, now=now, relaunch_desktop=relaunch_desktop, by=by,
                                  desktop_pid=desktop_pid, desktop_wait=desktop_wait, accepted=accepted)
    except JumpRefused as exc:
        return JumpOutcome(EXIT_REFUSED, f"jump {kind} refused: {exc}")


def _switch_locked(io, layout: Layout, *, kind: str, now: bool, relaunch_desktop: bool, by: str,
                   desktop_pid: int | None, desktop_wait: float, accepted) -> JumpOutcome:
    state = load_state(layout)
    layout = layout.with_state(state)
    active, target = _check_switchable(io, layout, state, kind)
    from_sha = state["slots"][active]["sha"]
    to_sha = state["slots"][target]["sha"]

    paused = io.pause()
    if not paused.ok:
        return JumpOutcome(EXIT_REFUSED, f"jump {kind} refused: {paused.line}", from_sha=from_sha, to_sha=to_sha)
    try:
        outcome = _switch_paused(io, layout, state, active, target, kind=kind, now=now, by=by,
                                 desktop_pid=desktop_pid, desktop_wait=desktop_wait,
                                 accepted=accepted if relaunch_desktop else None)
    except BaseException:
        with contextlib.suppress(Exception):
            io.resume()
        raise
    try:
        resumed = io.resume()
    except Exception as exc:
        resumed = flu.StepResult(False, f"hermes resume failed ({exc})")
    if not resumed.ok:
        outcome.notes.append(resumed.line)
        if outcome.exit_code == EXIT_OK:
            outcome.exit_code = EXIT_RESUME_FAILED
            outcome.summary = f"jump {kind} done but {resumed.line}"
    if relaunch_desktop and (outcome.exit_code in RELAUNCH_EXITS or outcome.desktop_closed):
        landed = _slot_at_the_end(io, layout, outcome.exit_code, active, target)
        relaunch = io.relaunch_desktop(landed)
        outcome.notes.append(relaunch.line)
        if relaunch.ok and outcome.exit_code in (EXIT_OK, EXIT_RESUME_FAILED):
            with contextlib.suppress(Exception):
                io.clear_restart_pending()
    return outcome


#: Outcomes reached only after Desktop was told to close (and did): it has to come back, whatever happened.
RELAUNCH_EXITS = (EXIT_OK, EXIT_RESUME_FAILED, EXIT_ROLLED_BACK, EXIT_ROLLBACK_FAILED)


def _slot_at_the_end(io, layout: Layout, exit_code: int, active: str, target: str) -> str:
    """The slot hermes-agent points at when the switch is over: the target after a switch, the old one after
    a rollback, and whatever the junction says when the rollback itself failed."""
    if exit_code in (EXIT_OK, EXIT_RESUME_FAILED):
        return target
    if exit_code in (EXIT_ROLLED_BACK, EXIT_REFUSED):
        return active
    linked = io.junction_target()
    for name in SLOT_NAMES:
        if linked is not None and same_path(linked, layout.slot_path(name)):
            return name
    return active


def _switch_paused(io, layout: Layout, state: dict, active: str, target: str, *, kind: str,
                   now: bool, by: str, desktop_pid: int | None, desktop_wait: float, accepted) -> JumpOutcome:
    from_sha = state["slots"][active]["sha"]
    to_sha = state["slots"][target]["sha"]
    cards = io.running_cards()
    live = io.live_sessions()
    gate = flu.evaluate_gate(cards, [])
    blockers = ([gate.line] if not gate.ok else []) + (
        [f"{len(live)} live gateway session(s) would be interrupted: " + "; ".join(live)] if live else [])
    if blockers and not now:
        return JumpOutcome(
            EXIT_REFUSED, f"jump {kind} refused: {'; '.join(blockers)} (pass --now to switch anyway)",
            from_sha=from_sha, to_sha=to_sha,
        )
    notes = [f"{len(cards)} running card(s) overridden by --now"] if cards else []
    if live:
        notes.append(f"{len(live)} live gateway session(s) interrupted by --now")

    smoke = io.run_check(target, "version")
    if not smoke.ok:
        append_publish_log(layout, io, {"step": kind, "slot": target, "outcome": "smoke-failed", "error": smoke.line})
        return JumpOutcome(
            EXIT_REFUSED, f"jump {kind} refused: smoke test of slot {target} failed, live slot unchanged: {smoke.line}",
            from_sha=from_sha, to_sha=to_sha,
        )
    notes.append(f"smoke slot {target}: {smoke.line}")

    if accepted is not None:
        accepted()
    if desktop_pid is not None:
        if not io.wait_for_pid_exit(desktop_pid, desktop_wait):
            reason = f"Desktop did not close within {desktop_wait:g} s"
            append_publish_log(layout, io, {"step": kind, "slot": target, "outcome": "desktop-wait-timeout",
                                            "error": reason})
            return JumpOutcome(EXIT_REFUSED, f"jump {kind} refused: {reason}", notes,
                               from_sha=from_sha, to_sha=to_sha)
        notes.append(f"Desktop (pid {desktop_pid}) closed")

    old_pid = io.gateway_pid()
    prior_ran = {name: state["slots"][name].get("last_ran_sha") for name in SLOT_NAMES}
    # Journal the intent before the one step that a rename cannot undo. If the process dies after this and
    # before the record is committed, the next run finishes (or undoes) the move from the junction, which is
    # the only thing a crash cannot leave half written.
    write_pending_switch(layout, {
        "schemaVersion": STATE_VERSION, "kind": kind, "by": by or "unknown", "active": active, "target": target,
        "from_sha": from_sha, "to_sha": to_sha, "at": stamp(io),
    })
    stopped = repointed = swapped = False

    try:
        stopped = True
        step = io.stop_gateway(interrupt=now)
        notes.append(step.line)
        if not step.ok:
            if io.gateway_running() and io.gateway_pid() == old_pid:
                # The gateway's own guard kept it up: work went live after the precheck. Nothing changed.
                reason = f"the gateway would not stop, nothing was changed: {step.line}"
                append_publish_log(layout, io, {"step": kind, "slot": target, "outcome": "stop-refused",
                                                "error": step.line})
                clear_pending_switch(layout)
                with contextlib.suppress(Exception):
                    refused = load_state(layout)
                    refused["last_failure"] = {"at": stamp(io), "kind": kind, "error": reason}
                    save_state(layout, refused)
                return JumpOutcome(EXIT_REFUSED, f"jump {kind} refused: {reason}", notes,
                                   from_sha=from_sha, to_sha=to_sha, desktop_closed=desktop_pid is not None)
            raise RuntimeError(step.line)
        io.repoint(layout.slot_path(target))
        repointed = True
        notes.append(f"hermes-agent -> slot {target}")
        # The link has moved: commit the record now, before anything that can fail, so state.json never
        # says the old slot while hermes-agent runs the new one.
        state["slots"][active]["last_ran_sha"] = from_sha
        state.pop("last_failure", None)
        commit_active(layout, state, target)
        notes.append(f"state.json + ACTIVE_SLOT -> slot {target}")
        swapped = io.swap_desktop_plugins(kind)
        notes.append("desktop-plugins swapped" if swapped else "desktop-plugins unchanged")
        step = io.start_gateway()
        notes.append(step.line)
        if not step.ok:
            raise RuntimeError(step.line)
        proof = io.prove_gateway(old_pid, to_sha)
        notes.append(proof.line)
        if not proof.ok:
            raise RuntimeError(proof.line)
        state = load_state(layout)
        layout = layout.with_state(state)
        state["slots"][active]["last_ran_sha"] = from_sha
        state["active"] = target
        state.pop("last_failure", None)
        state["history"].append({
            "at": stamp(io), "kind": kind, "by": by or "unknown",
            "from_slot": active, "to_slot": target, "from_sha": from_sha, "to_sha": to_sha, "outcome": "ok",
        })
        save_state(layout, state)
        clear_pending_switch(layout)
        append_publish_log(layout, io, {
            "step": kind, "slot": target, "sha": to_sha, "previous": active, "previous_sha": from_sha,
            "by": by or "unknown", "outcome": "switched",
        })
        io.write_restart_pending({
            "slot": target, "sha": to_sha, "at": stamp(io), "kind": kind,
            "reason": "Hermes Desktop is still running the previous slot; restart it to switch",
        })
        notes.append("wrote restart-pending.json (Desktop was not touched)")
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}" if not isinstance(exc, RuntimeError) else str(exc)
        notes.append(f"FAILED: {reason}")
        rollback_notes, broken = _rollback(
            io, layout, active, from_sha, old_pid, stopped=stopped, repointed=repointed, swapped=swapped)
        notes.extend(rollback_notes)
        outcome_name = "rollback_failed" if broken else "rolled_back"
        if not broken:
            # The record was committed as soon as the link moved; put it back with the link.
            with contextlib.suppress(Exception):
                back = load_state(layout)
                back["active"] = active
                for name in SLOT_NAMES:
                    back["slots"][name]["last_ran_sha"] = prior_ran[name]
                save_state(layout, back)
                write_active_file(layout, active)
                clear_pending_switch(layout)
        with contextlib.suppress(Exception):
            failed = load_state(layout)
            failed["last_failure"] = {"at": stamp(io), "kind": kind, "error": reason}
            failed["history"] = (failed["history"] + [{
                "at": stamp(io), "kind": kind, "by": by or "unknown", "from_slot": active, "to_slot": target,
                "from_sha": from_sha, "to_sha": to_sha, "outcome": outcome_name, "error": reason,
            }])[-HISTORY_LIMIT:]
            save_state(layout, failed)
        append_publish_log(layout, io, {
            "step": kind, "slot": target, "outcome": outcome_name.replace("_", "-"), "error": reason,
            **({"rollback_failed_steps": broken} if broken else {}),
        })
        if broken:
            return JumpOutcome(
                EXIT_ROLLBACK_FAILED,
                f"jump {kind} FAILED and rollback FAILED: {reason}. Steps that did not undo: {', '.join(broken)}. "
                + manual_recovery(layout, active),
                notes, from_sha=from_sha, to_sha=to_sha,
            )
        return JumpOutcome(
            EXIT_ROLLED_BACK, f"jump {kind} FAILED and rolled back: {reason}", notes,
            rolled_back=True, from_sha=from_sha, to_sha=to_sha,
        )
    return JumpOutcome(
        EXIT_OK, f"jump {kind} ok slot {active} -> {target} sha={to_sha}", notes,
        from_sha=from_sha, to_sha=to_sha,
    )


def manual_recovery(layout: Layout, slot: str) -> str:
    return (
        f"Manual recovery: make `{layout.junction.name}` a junction to `{layout.slot_path(slot)}` "
        f"(`rmdir {layout.junction}` then `mklink /J {layout.junction} {layout.slot_path(slot)}`), "
        "then run `hermes gateway restart --yes`."
    )


def _rollback(io, layout: Layout, active: str, from_sha: str, old_pid, *, stopped: bool, repointed: bool,
              swapped: bool) -> tuple[list[str], list[str]]:
    """Undo in reverse: plugins, junction, then bring the old gateway back. Each step is attempted.
    Returns the notes and the labels of the steps that did not undo."""
    notes: list[str] = []
    broken: list[str] = []

    def attempt(label: str, call, *, essential: bool = True):
        try:
            result = call()
        except Exception as exc:
            notes.append(f"rollback {label} failed: {exc}")
            if essential:
                broken.append(label)
            return None
        if isinstance(result, flu.StepResult):
            notes.append(f"rollback {label}: {result.line}")
            if essential and not result.ok:
                broken.append(label)
        return result

    if stopped:
        attempt("stop half-started gateway", lambda: io.stop_gateway(interrupt=True), essential=False)
    if swapped:
        attempt("desktop-plugins restore", lambda: io.restore_desktop_plugins() or flu.StepResult(True, "restored"))
    if repointed:
        attempt("junction", lambda: io.repoint(layout.slot_path(active)) or flu.StepResult(True, f"back on slot {active}"))
    if stopped:
        attempt("start old gateway", io.start_gateway)
        attempt("prove old gateway", lambda: io.prove_gateway(old_pid, from_sha))
    return notes, broken



# --- where the builds live (the GM's HyperDrive tree) ---------------------------------------

def tree_layout(home: str | Path, tree: str | Path) -> Layout:
    """The layout a tree folder gives: ``build_slot_a``/``build_slot_b`` and ``current`` under ``tree``."""
    tree = Path(tree)
    return Layout(Path(home), tuple((name, tree / f"build_slot_{name.lower()}") for name in SLOT_NAMES),
                  tree / "current")


def _layout_problems(tree: str | Path) -> list[str]:
    tree = Path(tree)
    problems: list[str] = []
    if not tree.is_dir():
        problems.append(f"{tree} is not a folder")
    for name in SLOT_NAMES:
        slot = tree / f"build_slot_{name.lower()}"
        if not slot.is_dir():
            problems.append(f"{slot} is missing: a tree keeps both build slots")
    current = tree / "current"
    if current.exists() and not is_link(current):
        problems.append(f"{current} is a real folder, not a junction: move it aside first (a junction is removed with rmdir)")
    return problems


def layout_config(layout: Layout, tree: str | Path) -> dict:
    new = tree_layout(layout.home, tree)
    return {"layout": {"slots": {name: str(new.slot_path(name)) for name in SLOT_NAMES},
                       "junction": str(new.junction)}}


def write_layout_config(layout: Layout, tree: str | Path) -> Path:
    """Record the tree in ``jump-config.json`` (merged into whatever else it holds)."""
    data = _read_json_quiet(layout.config_path)
    data.update(layout_config(layout, tree))
    layout.config_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(layout.config_path, data)
    return layout.config_path


def _retire_old_entries(layout: Layout, new: Layout, notes: list[str]) -> None:
    """Drop the old slot *junctions*; a real folder is named and left alone (it may be the live checkout)."""
    for name in SLOT_NAMES:
        old = layout.slots_root / name
        if Path(old) == Path(new.slot_path(name)):
            continue
        if is_link(old):
            remove_junction(old)
            notes.append(f"removed the old slot junction {old}")
        elif old.exists():
            notes.append(f"left {old} in place: it is a real folder, not a link")


def plan_layout(io, layout: Layout, *, tree: str | Path) -> JumpOutcome:
    new = tree_layout(layout.home, tree)
    problems = _layout_problems(tree)
    if problems:
        return JumpOutcome(EXIT_REFUSED, "jump layout refused: " + "; ".join(problems))
    lines = [
        f"slots: A -> {new.slot_path('A')}, B -> {new.slot_path('B')}",
        f"switch link: {new.junction} (flipped by switch/back; {layout.junction} is left alone until --cutover)",
        f"record it in {layout.config_path}",
        "retire the old entries: a junction is unlinked (never recursed), a real folder is left and named",
        "cutover (the GM-gated step): repoint " + f"{layout.junction} -> {new.junction}, refuse while the gateway or "
        "Desktop runs or a process sits inside the live folder",
    ]
    return _plan(lines, f"jump layout plan for {Path(tree)}")


def run_layout(io, layout: Layout, *, tree: str | Path, cutover: bool, by: str = "") -> JumpOutcome:
    """Point jump at a tree of builds. ``--apply`` records it; ``--cutover`` also flips the live link."""
    problems = _layout_problems(tree)
    if problems:
        raise JumpRefused("; ".join(problems))
    state = load_state(layout)
    layout = layout.with_state(state)
    active = state["active"]
    new = tree_layout(layout.home, tree)
    notes: list[str] = []

    if cutover:
        holders = list(io.gateway_holders()) + list(io.desktop_holders()) + list(io.processes_inside(layout.junction))
        if holders:
            raise JumpRefused("cutover needs the gateway, Desktop and every process inside the live folder stopped; "
                              "still running: " + ", ".join(holders))
        live_sha = state["slots"][active]["sha"]
        target = new.slot_path(active)
        try:
            head = io.head_of(target)
        except Exception as exc:
            raise JumpRefused(f"{target} is not a checkout of slot {active}: {exc}") from exc
        if head != live_sha:
            raise JumpRefused(f"{target} is at {head[:12]}, not at the live {live_sha[:12]}; prepare it first")
        if is_link(new.junction):
            if not same_path(os.path.realpath(new.junction), target):
                raise JumpRefused(f"{new.junction} already points at another slot; run switch-slot there first")
        elif new.junction.exists():
            raise JumpRefused(f"{new.junction} is a real folder, not a junction")

    config_path = write_layout_config(layout, tree)
    notes.append(f"recorded in {config_path}")

    if cutover:
        new.junction.parent.mkdir(parents=True, exist_ok=True)
        target = new.slot_path(active)
        if not is_link(new.junction):
            make_junction(new.junction, target)
            notes.append(f"created {new.junction} -> {target}")
        for name in SLOT_NAMES:
            state["slots"][name]["path"] = str(new.slot_path(name))
        state["junction"] = str(new.junction)
        save_state(layout, state)
        notes.append(f"state now names the tree's slots ({layout.state_path})")
        if hasattr(io, "layout"):
            io.layout = new
        io.repoint(new.junction)
        notes.append(f"{layout.junction} -> {new.junction}")
        _retire_old_entries(layout, new, notes)
    else:
        notes.append("running state unchanged: the paths take effect at --cutover")

    return JumpOutcome(EXIT_OK, f"jump layout {'applied' if cutover else 'recorded'}: {Path(tree)}", notes)




def _plan(lines: list[str], summary: str) -> JumpOutcome:
    return JumpOutcome(EXIT_OK, summary, [f"PLAN {line}" for line in lines])


def plan_prepare(io, layout: Layout, *, to: str | None, skip_desktop: bool) -> JumpOutcome:
    try:
        state = load_state(layout)
        layout = layout.with_state(state)
        active = require_agreement(io, layout, state, repair=False)
    except JumpRefused as exc:
        return JumpOutcome(EXIT_REFUSED, f"jump prepare refused: {exc}")
    slot = other(active)
    want = to or f"{state['remote']}/{state['branch']} tip"
    lines = [
        "take the update lock (hermes update and other jumps are excluded)",
        f"slot {slot} only (active is {active}; its files are not written): create if missing, fetch {state['remote']} "
        f"{state['branch']}, check out {want}",
        "build the Python environment through Hermes' own PM path (own installs/<key> for this slot)",
        "first launch of the slot (source completion), then stage desktop plugins into desktop-plugins.next",
        "skip the Desktop build (--skip-desktop)" if skip_desktop else "pnpm install, build and pack Desktop into the slot's apps/desktop/release",
        "checks on the slot: " + ", ".join(CHECK_NAMES),
        f"record the result in {layout.state_path}",
        "the gateway and Desktop keep running; re-run with --apply to do it",
    ]
    return _plan(lines, f"jump prepare plan for slot {slot}")


def plan_switch(io, layout: Layout, *, kind: str, now: bool, relaunch_desktop: bool) -> JumpOutcome:
    try:
        state = load_state(layout)
        layout = layout.with_state(state)
        active, target = _check_switchable(io, layout, state, kind, repair=False)
    except JumpRefused as exc:
        return JumpOutcome(EXIT_REFUSED, f"jump {kind} refused: {exc}")
    cards = io.running_cards()
    lines = [
        f"{kind}: slot {active} ({state['slots'][active]['sha']}) -> slot {target} ({state['slots'][target]['sha']})",
        "take the update lock; smoke `hermes --version` from the target slot",
        "hermes pause (quiet window); " + (
            f"{len(cards)} card(s) running: --now would override" if cards and not now else
            "board clear" if not cards else f"{len(cards)} card(s) running, overridden by --now"),
        "journal the intent at slots/pending-switch.json (a kill mid-swap is then recoverable)",
        "stop the gateway",
        f"build {layout.junction}.next, swap it in (the live junction is restored if anything fails)",
        "swap desktop-plugins from desktop-plugins.next (or .prev on back)",
        "start the gateway; prove a new pid, /health 200 and the new sha",
        "on any failure after the junction moved: put it back and restart the old gateway",
        "commit state.json + ACTIVE_SLOT as soon as the link has moved (a kill after that is finished by the next run); then publish.log, hermes resume, restart-pending.json (Desktop is not touched)",
    ]
    if relaunch_desktop:
        lines.append("wait for Desktop to exit, then launch the new slot's Hermes.exe")
    lines.append("re-run with --apply to do it")
    return _plan(lines, f"jump {kind} plan")


# --- adopt (J3) ----------------------------------------------------------------------------

ADOPT_SLOT = "A"


def _holding(labels) -> str:
    """`` (holding the home: pid 4242 python.exe)`` when the holder can be named, else nothing."""
    labels = list(labels or [])
    return f" (holding the home: {', '.join(labels)})" if labels else ""


def _adopt_preflight(io, layout: Layout) -> None:
    if layout.state_path.exists():
        raise JumpRefused(f"{layout.state_path} exists: this install is already adopted")
    live = layout.junction
    if is_link(live):
        raise JumpRefused(f"{live} is already a junction; nothing to adopt")
    if not live.is_dir():
        raise JumpRefused(f"{live} is not a folder")
    if not (live / ".git").exists():
        raise JumpRefused(f"{live} is not a git checkout")
    if layout.slot_path(ADOPT_SLOT).exists():
        raise JumpRefused(f"{layout.slot_path(ADOPT_SLOT)} already exists; refusing to overwrite it")
    if io.head_of(live) is None:
        raise JumpRefused(f"cannot read the commit of {live}")
    if io.gateway_running():
        raise JumpRefused("the gateway is running: stop it first" + _holding(io.gateway_holders()))
    if io.desktop_running():
        raise JumpRefused("Hermes Desktop is running: close it first" + _holding(io.desktop_holders()))


def plan_adopt(io, layout: Layout) -> JumpOutcome:
    try:
        _adopt_preflight(io, layout)
        inside = io.processes_inside(layout.junction)
        if inside:
            raise JumpRefused("processes still run from inside the live folder: " + "; ".join(inside))
    except JumpRefused as exc:
        return JumpOutcome(EXIT_REFUSED, f"jump adopt refused: {exc}")
    slot = layout.slot_path(ADOPT_SLOT)
    lines = [
        f"preconditions hold: gateway and Desktop stopped, no process inside {layout.junction}",
        "take the update lock",
        f"rename {layout.junction} -> {slot} (same volume; if it fails nothing has changed)",
        f"junction {layout.junction} -> {slot}",
        "seed the environment: installs/<key of the new path> -> installs/<key of the old path> (a junction; nothing is copied)",
        f"git -C {slot} worktree repair (agent worktrees then name {slot} by its real path)",
        "verify from the new layout: " + ", ".join(CHECK_NAMES) + "; any failure undoes every step above",
        "write state.json (active A), ACTIVE_SLOT, publish.log; the gateway stays stopped for the operator to start",
        "if the helper is ever killed between the rename and the junction (no hermes-agent folder exists): "
        + adopt_recovery(layout),
        "re-run with --apply to do it",
    ]
    return _plan(lines, "jump adopt plan")


def run_adopt(io, layout: Layout, *, wait_seconds: float = 0.0, by: str = "") -> JumpOutcome:
    """Turn today's real ``hermes-agent`` folder into slot A and put a junction in its place."""
    try:
        with io.lock():
            _adopt_preflight(io, layout)
            if not io.wait_until_nothing_inside(layout.junction, wait_seconds):
                raise JumpRefused(
                    "processes still run from inside the live folder: " + "; ".join(io.processes_inside(layout.junction))
                )
            return _adopt_locked(io, layout, by=by)
    except JumpRefused as exc:
        return JumpOutcome(EXIT_REFUSED, f"jump adopt refused: {exc}")


def _adopt_locked(io, layout: Layout, *, by: str = "") -> JumpOutcome:
    live = layout.junction
    slot_a = layout.slot_path(ADOPT_SLOT)
    sha = io.head_of(live)
    keys = io.env_keys(live, slot_a)
    notes: list[str] = []
    layout.slots_root.mkdir(parents=True, exist_ok=True)
    done: list[str] = []

    def undo() -> None:
        # The worktree repair goes last: it must see the old path as a real folder again.
        for label in [*(x for x in reversed(done) if x != "verify-repair"), *(x for x in done if x == "verify-repair")]:
            try:
                if label == "verify-repair":
                    io.repair_worktrees(live)
                elif label == "seed":
                    io.unseed_env(keys)
                elif label == "junction":
                    io.remove_junction()
                elif label == "rename":
                    io.rename(slot_a, live)
                notes.append(f"undo {label}: ok")
            except Exception as exc:
                notes.append(f"undo {label} FAILED: {exc}")

    try:
        io.rename(live, slot_a)
        done.append("rename")
        notes.append(f"{live} -> {slot_a}")
    except OSError as exc:
        return JumpOutcome(EXIT_REFUSED, f"jump adopt refused: could not rename the live folder, nothing changed: {exc}")
    try:
        io.repoint(slot_a)
        done.append("junction")
        notes.append(f"hermes-agent -> {slot_a}")
        seeded = io.seed_env(keys)
        notes.append(f"env seed: {seeded.line}")
        if not seeded.ok:
            raise RuntimeError(seeded.line)
        done.append("seed")
        repaired = io.repair_worktrees(slot_a)
        notes.append(f"worktree repair: {repaired.line}")
        done.append("verify-repair")
        if not repaired.ok:
            raise RuntimeError(repaired.line)
        checks = {}
        for name in CHECK_NAMES:
            result = io.run_check(ADOPT_SLOT, name)
            checks[name] = {"ok": result.ok, "detail": result.line}
            notes.append(f"verify {name}: {'ok' if result.ok else 'FAILED'} {result.line}")
        failed = [n for n, c in checks.items() if not c["ok"]]
        if failed:
            raise RuntimeError("verification failed: " + ", ".join(failed))
        remote, branch = io.tracking(slot_a) or (DEFAULT_REMOTE, DEFAULT_BRANCH)
        notes.append(f"tracking: {remote}/{branch}")
        state = new_state(ADOPT_SLOT, active_sha=sha, now=stamp(io), remote=remote, branch=branch, layout=layout)
        state["slots"][ADOPT_SLOT]["checks"] = checks
        state["slots"][ADOPT_SLOT]["adopted"] = True
        state["history"].append({
            "at": stamp(io), "kind": "adopt", "by": by or "unknown", "from_slot": None, "to_slot": ADOPT_SLOT,
            "from_sha": sha, "to_sha": sha, "outcome": "ok",
        })
        save_state(layout, state)
        write_active_file(layout, ADOPT_SLOT)
        append_publish_log(layout, io, {"step": "adopt", "slot": ADOPT_SLOT, "sha": sha, "outcome": "adopted"})
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {exc}"
        notes.append(f"FAILED: {reason}")
        undo()
        for leftover in (layout.state_path, layout.active_slot_file):
            with contextlib.suppress(OSError):
                leftover.unlink()
        append_publish_log(layout, io, {"step": "adopt", "outcome": "undone", "error": reason})
        return JumpOutcome(
            EXIT_ROLLED_BACK, f"jump adopt FAILED and undone: {reason}. If hermes-agent is missing anyway: "
            + adopt_recovery(layout), notes, rolled_back=True, to_sha=sha,
        )
    return JumpOutcome(
        EXIT_OK,
        f"jump adopt ok: slot {ADOPT_SLOT} sha={sha}; the gateway is still stopped "
        "(start it with `hermes gateway restart --yes --detach`)",
        notes, to_sha=sha,
    )


def adopt_recovery(layout: Layout) -> str:
    return (
        f"Manual recovery: `ren {layout.slot_path(ADOPT_SLOT)} {layout.junction.name}` (from {layout.home}; "
        "remove the `hermes-agent` junction first if one exists), then delete a stale lock "
        f"({layout.slots_root / '.hermes-update.lock'} and the update marker) if one is left."
    )


# --- status --------------------------------------------------------------------------------


def _recover_quietly(io, layout: Layout, state: dict) -> list[str]:
    """``hermes jump status`` is also the repair surface: if a previous run was killed between the link swap
    and the record, it records what the junction says. It refuses to touch anything while a jump holds the
    lock, and a journal it cannot interpret is reported, never guessed at."""
    if io.lock_holder() is not None:
        return []
    try:
        return reconcile(io, layout, state)
    except JumpRefused as exc:
        return [f"not repaired: {exc}"]


def status_report(layout: Layout, io) -> dict:
    state = load_state(layout)
    layout = layout.with_state(state)
    notes = _recover_quietly(io, layout, state)
    active = state["active"]
    inactive = other(active)
    linked = io.junction_target()
    report = {
        "active": active,
        "recovery_notes": notes,
        "last_recovery": state.get("last_recovery"),
        "active_sha": state["slots"][active].get("sha"),
        "junction_ok": linked is not None and same_path(linked, layout.slot_path(active)),
        "junction_target": str(linked) if linked else None,
        "other": inactive,
        "other_state": state["slots"][inactive],
        "history": state["history"][-STATUS_HISTORY:][::-1],
        "last_failure": state.get("last_failure"),
        "restart_pending": layout.restart_pending_path.is_file(),
    }
    return report


FETCH_TIMEOUT_SECONDS = 60
STATUS_SCHEMA = 1


def _slot_contract(io, record: dict, slot: str) -> dict:
    sha = record.get("sha")
    checks = record.get("checks") or {}
    return {
        "sha": sha,
        "subject": io.commit_subject(slot, sha) if sha else None,
        "prepared": bool(sha) and bool(record.get("ready")),
        "checks_ok": bool(checks) and all(bool(c.get("ok")) for c in checks.values()),
        "prepared_at": record.get("prepared_at"),
        "last_ran_sha": record.get("last_ran_sha"),
    }


def status_contract(layout: Layout, io, *, fetch: bool = False) -> tuple[dict, list[str]]:
    """The machine-readable status Desktop parses (``hermes jump status --json``), plus warnings for stderr.
    Without ``fetch`` it never uses the network."""
    state = load_state(layout)
    layout = layout.with_state(state)
    warnings = _recover_quietly(io, layout, state)
    if fetch:
        problem = io.fetch_upstream(state["remote"], state["branch"], FETCH_TIMEOUT_SECONDS)
        if problem:
            warnings.append(f"fetch failed, showing the last known upstream: {problem}")
    busy = io.lock_holder() is not None
    preparing = next((r for r in state["slots"].values() if r.get("state") == "preparing"), None)
    failure = state.get("last_failure")
    return {
        "schema": STATUS_SCHEMA,
        "active": state["active"],
        "slots": {name: _slot_contract(io, state["slots"][name], name) for name in SLOT_NAMES},
        "busy": busy,
        "step": (preparing.get("step") if preparing and busy else None),
        "restart_pending": layout.restart_pending_path.is_file(),
        "upstream": io.upstream(state["remote"], state["branch"]),
        "history": [
            {
                "at": h.get("at"), "from": h.get("from_sha"), "to": h.get("to_sha"), "by": h.get("by", "unknown"),
                "kind": h.get("kind"), "outcome": h.get("outcome", "ok"),
            }
            for h in reversed(state["history"])
        ],
        "last_failure": f"{failure.get('kind')}: {failure.get('error')}" if isinstance(failure, dict) else None,
    }, warnings


def format_status(report: dict) -> str:
    other_state = report["other_state"]
    lines = [
        f"active slot : {report['active']}  sha {report['active_sha']}",
        f"hermes-agent: {'ok' if report['junction_ok'] else 'MISMATCH'} -> {report['junction_target']}",
    ]
    recovered = report.get("last_recovery")
    if isinstance(recovered, dict):
        lines.append(f"recovered   : state.json said {recovered.get('was')}, "
                     f"{Path(str(recovered.get('junction'))).name} pointed at slot {recovered.get('slot')} "
                     f"({recovered.get('at')})")
    sha = other_state.get("sha")
    if sha:
        state = "ready" if other_state.get("ready") else "NOT READY"
        lines.append(f"slot {report['other']}      : sha {sha}  {state}  prepared {other_state.get('prepared_at')}")
        for name, check in (other_state.get("checks") or {}).items():
            lines.append(f"  check {name}: {'ok' if check.get('ok') else 'FAILED'} {check.get('detail', '')}".rstrip())
        if other_state.get("error"):
            lines.append(f"  error: {other_state['error']}")
    elif other_state.get("state") == "preparing":
        lines.append(f"slot {report['other']}      : preparing since {other_state.get('started_at')}")
    else:
        lines.append(f"slot {report['other']}      : empty (run `hermes jump prepare`)")
    if report["restart_pending"]:
        lines.append("Desktop restart is pending (it still runs the previous slot)")
    if report.get("last_failure"):
        failure = report["last_failure"]
        lines.append(f"last failed {failure.get('kind')} at {failure.get('at')}: {failure.get('error')}")
    lines.append("recent switches:" if report["history"] else "recent switches: none")
    for entry in report["history"]:
        lines.append(
            f"  {entry['at']}  {entry['kind']:6} {entry['from_slot']}->{entry['to_slot']} "
            f"{str(entry['from_sha'])[:12]} -> {str(entry['to_sha'])[:12]}  by {entry['by']}"
        )
    return "\n".join(lines)


# --- helper outside the slots --------------------------------------------------------------


def _source_dir() -> Path:
    return Path(__file__).resolve().parent


def install_helper(layout: Layout, *, source_dir: Path | None = None) -> Path:
    """Copy the switch helper under ``slots/.jump/<digest>`` and return the folder to put on ``sys.path``.

    Keyed by the digest of its own files, so a newer version never overwrites a helper another
    switch is still running."""
    source = Path(source_dir) if source_dir is not None else _source_dir()
    blobs = {name: (source / name).read_bytes() for name in HELPER_FILES}
    digest = hashlib.sha256(b"".join(blobs[name] for name in HELPER_FILES)).hexdigest()[:12]
    root = layout.helper_root / digest
    package = root / "hermes_cli"
    if (root / ".complete").is_file():
        return root
    staging = layout.helper_root / f".{digest}.{os.getpid()}.tmp"
    shutil.rmtree(staging, ignore_errors=True)
    (staging / "hermes_cli").mkdir(parents=True)
    (staging / "hermes_cli" / "__init__.py").write_text('"""Jump helper copy."""\n', encoding="utf-8")
    for name, data in blobs.items():
        (staging / "hermes_cli" / name).write_bytes(data)
    (staging / ".complete").write_text(digest, encoding="utf-8")
    shutil.rmtree(root, ignore_errors=True)
    os.replace(staging, root)
    del package
    return root


def helper_python() -> str:
    """An interpreter that is not inside a slot: the base of the venv this process runs in."""
    return getattr(sys, "_base_executable", None) or sys.executable


_HELPER_BOOT = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from hermes_cli.jump import helper_main; sys.exit(helper_main(sys.argv[2:]))"
)


def helper_argv(package_root: Path, args: list[str], *, python: str | None = None) -> list[str]:
    return [python or helper_python(), "-I", "-c", _HELPER_BOOT, str(package_root), *args]


def helper_env(layout: Layout) -> dict[str, str]:
    env = dict(os.environ)
    env["HERMES_HOME"] = str(layout.home)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    return env


def default_actor() -> str:
    return os.environ.get("HERMES_JUMP_BY") or os.environ.get("HERMES_KANBAN_TASK") or _user()


def _user() -> str:
    try:
        import getpass

        return getpass.getuser()
    except Exception:
        return "unknown"


# --- CLI -----------------------------------------------------------------------------------


UPDATE_REFUSAL = "This install updates through `hermes jump` (Desktop: Settings > About > Hermes updates)"


def slotted_install_refusal(layout: Layout | None = None) -> str | None:
    """The message ``hermes update`` prints on a slotted install (``slots/state.json`` exists), else None:
    an update there would write straight into the running slot."""
    layout = layout or current_layout()
    return UPDATE_REFUSAL if layout.state_path.is_file() else None


def current_layout() -> Layout:
    from hermes_constants import get_default_hermes_root

    return Layout.for_home(get_default_hermes_root())


def main(args, *, layout: Layout | None = None, io=None, spawn=None) -> int:
    """``hermes jump`` entry. ``io`` and ``spawn`` are test seams. Without ``--apply`` it only plans."""
    layout = layout or current_layout()
    action = getattr(args, "jump_command", None)
    if action is None:
        print("usage: hermes jump {status,prepare,switch,back,adopt} (see --help)")
        return EXIT_REFUSED
    if io is None:
        from hermes_cli.jump_io import RealJumpIO

        io = RealJumpIO(layout)
    apply = bool(getattr(args, "apply", False))
    if action == "status":
        try:
            contract, warnings = status_contract(layout, io, fetch=bool(getattr(args, "fetch", False)))
            report = None if getattr(args, "json", False) else status_report(layout, io)
        except JumpRefused as exc:
            print(f"jump status: {exc}")
            return EXIT_REFUSED
        for warning in warnings:
            print(warning, file=sys.stderr)
        print(json.dumps(contract, indent=2) if report is None else format_status(report))
        return EXIT_OK
    if action == "layout":
        tree = getattr(args, "tree", None)
        if not tree:
            print("REFUSED: jump layout needs --tree (for example C:\\HyperDrive_GM)", file=sys.stderr)
            return EXIT_REFUSED
        try:
            outcome = (run_layout(io, layout, tree=tree, cutover=bool(getattr(args, "cutover", False)),
                                  by=default_actor()) if apply else plan_layout(io, layout, tree=tree))
        except JumpRefused as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return EXIT_REFUSED
        _print_outcome(outcome)
        return outcome.exit_code
    if action == "prepare" and getattr(args, "auto", False):
        if getattr(args, "to", None) or getattr(args, "skip_desktop", False) or getattr(args, "dry_run", False):
            print("REFUSED: --auto takes no other arguments (it picks the fetched tip itself and implies --apply)",
                  file=sys.stderr)
            return EXIT_REFUSED
        outcome = run_auto(io, layout)
        _print_outcome(outcome)
        if outcome.exit_code == EXIT_REFUSED:
            print(f"REFUSED: {refusal_reason(outcome.summary)}", file=sys.stderr)
        return outcome.exit_code
    if action == "prepare":
        to, skip = getattr(args, "to", None), bool(getattr(args, "skip_desktop", False))
        outcome = run_prepare(io, layout, to=to, skip_desktop=skip) if apply else plan_prepare(
            io, layout, to=to, skip_desktop=skip)
        _print_outcome(outcome)
        return outcome.exit_code
    if action in ("switch", "back"):
        problem = _desktop_wait_problem(args)
        if problem:
            print(f"REFUSED: {problem}", file=sys.stderr)
            return EXIT_REFUSED
    if action in ("switch", "back", "adopt"):
        if not apply:
            plan = (plan_adopt(io, layout) if action == "adopt" else plan_switch(
                io, layout, kind=action, now=bool(getattr(args, "now", False)),
                relaunch_desktop=bool(getattr(args, "relaunch_desktop", False))))
            _print_outcome(plan)
            return plan.exit_code
        return _run_via_helper(layout, action, args, spawn=spawn)
    print(f"jump: unknown command {action!r}")
    return EXIT_REFUSED


def refusal_reason(summary: str) -> str:
    """``jump switch refused: <reason>`` -> ``<reason>``."""
    return summary.split(" refused: ", 1)[-1]


def announce_accepted() -> None:
    """The handshake line Desktop waits for: every precheck passed, it may close now."""
    print("ACCEPTED", flush=True)


def _desktop_wait_problem(args) -> str | None:
    pid = getattr(args, "desktop_pid", None)
    if pid is None:
        return None
    if not getattr(args, "relaunch_desktop", False):
        return "--desktop-pid only applies together with --relaunch-desktop"
    if getattr(args, "detach", False):
        return "--desktop-pid needs the ACCEPTED handshake on stdout, so it cannot run with --detach"
    if pid <= 0:
        return f"--desktop-pid must be a positive process id, got {pid}"
    if getattr(args, "desktop_wait_timeout", DEFAULT_DESKTOP_WAIT) <= 0:
        return "--desktop-wait-timeout must be greater than zero"
    return None


def _print_outcome(outcome: JumpOutcome) -> None:
    for line in outcome.notes:
        print(f"  {line}")
    print(outcome.summary)


def _helper_cli_args(action: str, args) -> list[str]:
    out = [action, "--by", getattr(args, "by", None) or default_actor()]
    if getattr(args, "now", False):
        out.append("--now")
    if getattr(args, "relaunch_desktop", False):
        out.append("--relaunch-desktop")
    if getattr(args, "desktop_pid", None) is not None:
        out += ["--desktop-pid", str(args.desktop_pid),
                "--desktop-wait-timeout", str(getattr(args, "desktop_wait_timeout", DEFAULT_DESKTOP_WAIT))]
    if action == "adopt":
        out += ["--wait-seconds", str(getattr(args, "wait_seconds", 60))]
    return out


def _ancestor_images() -> list[str]:
    """Executables of the processes that started this one (a launcher exe in the live folder counts)."""
    try:
        import psutil
    except ImportError:
        return []
    images = []
    try:
        for parent in psutil.Process().parents():
            images.append(parent.exe())
    except (psutil.Error, OSError):
        pass
    return images


def _inside(layout: Layout) -> bool:
    """True when this process or one that started it runs from inside the live folder: it must not wait for itself."""
    target = os.path.normcase(str(layout.junction))
    own = (sys.executable, os.getcwd(), sys.prefix, *_ancestor_images())
    return any(os.path.normcase(str(p)).startswith(target) for p in own)


def _run_via_helper(layout: Layout, action: str, args, *, spawn=None) -> int:
    package_root = install_helper(layout)
    argv = helper_argv(package_root, _helper_cli_args(action, args))
    env = helper_env(layout)
    detach = bool(getattr(args, "detach", False)) or (action == "adopt" and _inside(layout))
    if spawn is not None:
        return spawn(argv, env, detach)
    flags = 0
    if os.name == "nt":
        flags = (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP) if detach else CREATE_NO_WINDOW
    if detach:
        layout.slots_root.mkdir(parents=True, exist_ok=True)
        with open(layout.switch_log_path, "ab") as log:
            subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,  # detached-spawn: ok
                             creationflags=flags, cwd=str(layout.slots_root))
        print(f"jump {action} started in the background; progress: {layout.switch_log_path}")
        return EXIT_OK
    return _relay(argv, env, flags, str(layout.slots_root))


def _relay(argv: list[str], env: dict, flags: int, cwd: str) -> int:
    """Run the helper and pass its stdout through line by line as it is written (Desktop waits for ACCEPTED
    while the helper is still running). A reader that went away (Desktop closed) must not stop the switch."""
    import threading

    proc = subprocess.Popen(argv, env=env, creationflags=flags, cwd=cwd, stdin=subprocess.DEVNULL,  # helper: ok
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace")
    errors: list[str] = []
    drain = threading.Thread(target=lambda: errors.extend(proc.stderr), daemon=True)
    drain.start()
    reader_gone = False
    for line in proc.stdout:
        if reader_gone:
            continue
        try:
            print(line, end="", flush=True)
        except OSError:
            reader_gone = True
    code = proc.wait()
    drain.join(timeout=5)
    with contextlib.suppress(OSError):
        print("".join(errors), end="", file=sys.stderr, flush=True)
    return code


def helper_main(argv: list[str]) -> int:
    """Runs from ``slots/.jump/<digest>/``: switch, back and adopt (the operations that move the junction)."""
    import argparse

    parser = argparse.ArgumentParser(prog="jump-helper")
    parser.add_argument("kind", choices=("switch", "back", "adopt"))
    parser.add_argument("--by", default="")
    parser.add_argument("--now", action="store_true")
    parser.add_argument("--relaunch-desktop", action="store_true")
    parser.add_argument("--desktop-pid", type=int, default=None)
    parser.add_argument("--desktop-wait-timeout", type=float, default=DEFAULT_DESKTOP_WAIT)
    parser.add_argument("--wait-seconds", type=float, default=60.0)
    args = parser.parse_args(argv)
    from hermes_cli.jump_io import RealJumpIO

    layout = Layout.for_home(Path(os.environ["HERMES_HOME"]))
    io = RealJumpIO(layout)
    if args.kind == "adopt":
        outcome = run_adopt(io, layout, wait_seconds=args.wait_seconds, by=args.by)
    else:
        outcome = run_switch(io, layout, kind=args.kind, now=args.now,
                             relaunch_desktop=args.relaunch_desktop, by=args.by,
                             desktop_pid=args.desktop_pid, desktop_wait=args.desktop_wait_timeout,
                             accepted=announce_accepted)
    with contextlib.suppress(OSError):
        atomic_write_json(layout.last_switch_path, {
            "at": stamp(io), "kind": args.kind, "exit_code": outcome.exit_code, "summary": outcome.summary,
            "notes": outcome.notes, "rolled_back": outcome.rolled_back,
            "from_sha": outcome.from_sha, "to_sha": outcome.to_sha,
        })
    _print_outcome(outcome)
    if outcome.exit_code == EXIT_REFUSED:
        print(f"REFUSED: {refusal_reason(outcome.summary)}", file=sys.stderr, flush=True)
    return outcome.exit_code

