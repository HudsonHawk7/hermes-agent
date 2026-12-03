"""The Cup's files in its folder (:func:`cup.lock.cup_dir`).

- ``cup.json``: the frozen cup, written once at Start.
- ``events.jsonl``: append-only, one ``os.write`` of one line per event, then fsync. Ids are
  deterministic, so re-appending an event already stored writes nothing and a restart cannot double
  count. A torn last line (a crash mid-write) is ignored and, by the writer, cut off.
- ``windows/<id>.json``: window summaries, replaced atomically.
- ``paths/<id>.jsonl``: the 1 Hz path, gzipped to ``.jsonl.gz`` once the window is over.
- ``control.json``: the command channel from the routes to the runner.

Every runner write first checks the disk. Under 500 MB free, or any OSError while writing, the store
halts: it remembers a plain reason (``halted_reason``), raises :class:`CupHalted` and leaves no
partial line or file behind. The old collector died on exactly that disk-full write.
"""
from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
import errno
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from typing import NoReturn

from hermes_constants import mkdir_under_hermes_home
from pm.filesystem import durable_write_bytes, retry_held

from .lock import now_ms, root_of

CUP_FILE = "cup.json"
EVENTS_FILE = "events.jsonl"
CONTROL_FILE = "control.json"
WINDOWS_DIR = "windows"
PATHS_DIR = "paths"
ARCHIVE_DIR = "archive"
MIN_FREE_BYTES = 500 * 1024 * 1024
FOLDER_CAP_BYTES = 100 * 1024 * 1024
CONTROL_COMMANDS = ("start", "pause", "resume")
EVENT_KINDS = frozenset({
    "window_open", "decision", "fill", "exit", "skip", "window_close", "settle", "void", "runner_gap",
    "problem",
})
_UNWINDOWED_KINDS = frozenset({"runner_gap", "problem"})
_STORE_OWNED = ("id", "epoch", "ts_ms")
_MB = 1024 * 1024
# ':' cannot appear in a Windows file name, so it becomes '_', which ids may not contain.
_WINDOW_ID = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.:-]{0,126}[A-Za-z0-9])?")
_CUP_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")
_O_BINARY = getattr(os, "O_BINARY", 0)


class CupHalted(RuntimeError):
    """The store stopped writing; ``reason`` is the sentence the runner shows."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CupExists(RuntimeError):
    """Start was asked for while a cup is already in the folder."""


class CupMissing(RuntimeError):
    """No cup has been started in the folder."""


class CupRulesChanged(RuntimeError):
    """The rules differ from the ones frozen at Start."""


class CupFileCorrupt(ValueError):
    """``cup.json`` or ``control.json`` is not what the store wrote."""


class EventsCorrupt(ValueError):
    """A line of ``events.jsonl`` before the last one is not an event."""


class EventConflict(ValueError):
    """An event carries an id the store has with other fields, or one the store would not assign."""


def rules_sha256(rules: list[dict]) -> str:
    """sha256 over canonical JSON (sorted keys, no spaces, UTF-8)."""
    canonical = json.dumps(rules, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _dumps(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _file_stem(window_id: str) -> str:
    if not isinstance(window_id, str) or not _WINDOW_ID.fullmatch(window_id) or ".." in window_id:
        raise ValueError(f"window id {window_id!r} cannot name a file")
    return window_id.replace(":", "_")


def _parse_events(data: bytes) -> tuple[list[dict], int]:
    """The events on complete lines and the byte length those lines cover; bytes after the last
    newline are a torn write and are not an event."""
    complete = data.rfind(b"\n") + 1
    events = []
    for number, raw in enumerate(data[:complete].split(b"\n")[:-1], start=1):
        try:
            event = json.loads(raw)
        except ValueError as exc:
            raise EventsCorrupt(f"{EVENTS_FILE} line {number} is corrupt: {exc}") from exc
        if not isinstance(event, dict) or not isinstance(event.get("id"), str) or event.get("kind") not in EVENT_KINDS:
            raise EventsCorrupt(f"{EVENTS_FILE} line {number} is not a cup event")
        events.append(event)
    return events, complete


def _payload(event: dict) -> dict:
    return {key: value for key, value in event.items() if key not in _STORE_OWNED}


def _event_key(payload: dict) -> tuple[str, str, str]:
    return payload.get("window") or "-", payload.get("strategy") or "-", payload["kind"]


def _checked_payload(event: dict) -> dict:
    if not isinstance(event, dict):
        raise TypeError(f"an event is a dict, not {type(event).__name__}")
    kind = event.get("kind")
    if kind not in EVENT_KINDS:
        raise ValueError(f"unknown event kind {kind!r}")
    window, strategy = event.get("window"), event.get("strategy")
    if kind not in _UNWINDOWED_KINDS and not window:
        raise ValueError(f"a {kind} event needs a window")
    for name, part in (("window", window), ("strategy", strategy)):
        if part is not None and (not isinstance(part, str) or not part or "|" in part):
            raise ValueError(f"event {name} {part!r} must be a non-empty string without '|'")
    ts_ms = event.get("ts_ms")
    if ts_ms is not None and (not isinstance(ts_ms, int) or isinstance(ts_ms, bool)):
        raise ValueError(f"ts_ms must be integer milliseconds, not {ts_ms!r}")
    try:
        return json.loads(_dumps(_payload(event)))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"a {kind} event must be plain JSON (decimals as strings): {exc}") from exc


class CupStore:
    """The cup folder *directory*. *epoch* is the runner's epoch from its lock; a store without one
    (a route) reads files and writes ``control.json`` only.

    *disk_usage* and *fd_write* stand in for ``shutil.disk_usage`` and ``os.write`` so tests can
    produce a full disk.
    """

    def __init__(self, directory: Path, epoch: int | None, *, clock: Callable[[], int] = now_ms,
                 disk_usage: Callable = shutil.disk_usage,
                 fd_write: Callable[[int, bytes], int] = os.write) -> None:
        self.dir = Path(directory)
        self.epoch = epoch
        self.halted_reason: str | None = None
        self._clock = clock
        self._disk_usage = disk_usage
        self._fd_write = fd_write
        self._by_id: dict[str, dict] | None = None
        self._by_key: dict[tuple[str, str, str], list[dict]] = {}
        self._indexed_size = 0

    @property
    def cup_path(self) -> Path:
        return self.dir / CUP_FILE

    @property
    def events_path(self) -> Path:
        return self.dir / EVENTS_FILE

    @property
    def control_path(self) -> Path:
        return self.dir / CONTROL_FILE

    def window_path(self, window_id: str) -> Path:
        return self.dir / WINDOWS_DIR / f"{_file_stem(window_id)}.json"

    def path_file(self, window_id: str, *, packed: bool = False) -> Path:
        return self.dir / PATHS_DIR / f"{_file_stem(window_id)}.jsonl{'.gz' if packed else ''}"

    # --- disk guard -------------------------------------------------------------------------

    def disk_ok(self) -> tuple[bool, str]:
        anchor = self.dir
        while not anchor.exists() and anchor.parent != anchor:
            anchor = anchor.parent
        try:
            free = self._disk_usage(anchor).free
        except OSError as exc:
            return False, f"halted: disk check failed ({exc})"
        if free < MIN_FREE_BYTES:
            return False, f"halted: disk has {free // _MB} MB free, under the {MIN_FREE_BYTES // _MB} MB floor"
        return True, f"disk has {free // _MB} MB free"

    def folder_bytes(self) -> int:
        """Bytes under the cup folder, ``replay/`` included; archived cups are not counted."""
        total = 0

        def fail(error: OSError) -> NoReturn:
            raise error

        for current, dirnames, filenames in os.walk(self.dir, onerror=fail):
            if Path(current) == self.dir and ARCHIVE_DIR in dirnames:
                dirnames.remove(ARCHIVE_DIR)
            for name in filenames:
                with suppress(FileNotFoundError):  # a temp file replaced since the listing
                    total += os.stat(os.path.join(current, name)).st_size
        return total

    def over_cap(self, cap_bytes: int = FOLDER_CAP_BYTES) -> bool:
        return self.folder_bytes() > cap_bytes

    def _halt(self, reason: str, cause: BaseException | None = None) -> NoReturn:
        self.halted_reason = reason
        raise CupHalted(reason) from cause

    def _write_failed(self, exc: OSError, what: str) -> NoReturn:
        if exc.errno == errno.ENOSPC:
            self._halt(f"halted: disk full while writing {what} ({exc})", exc)
        self._halt(f"halted: disk write failed on {what} ({exc})", exc)

    def _guard(self) -> None:
        if self.epoch is None:
            raise RuntimeError("this store has no epoch: only the runner that holds the lock writes the cup")
        if self.halted_reason is not None:
            raise CupHalted(self.halted_reason)
        ok, reason = self.disk_ok()
        if not ok:
            self._halt(reason)

    def _write_atomic(self, path: Path, obj, what: str) -> None:
        data = _dumps(obj)
        try:
            mkdir_under_hermes_home(path.parent)
            durable_write_bytes(path, data)
        except OSError as exc:
            self._write_failed(exc, what)

    def _append_bytes(self, path: Path, data: bytes, what: str) -> int:
        """One ``os.write`` of *data* at the end of *path*, then fsync; the file's new size. On a
        failed or short write the file is cut back to its old size before the store halts."""
        try:
            mkdir_under_hermes_home(path.parent)
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _O_BINARY, 0o600)
        except OSError as exc:
            self._write_failed(exc, what)
        try:
            start = None
            try:
                start = os.fstat(fd).st_size
                written = self._fd_write(fd, data)
                if written == len(data):
                    os.fsync(fd)
                    return start + written
            except OSError as exc:
                if start is not None:
                    with suppress(OSError):
                        os.ftruncate(fd, start)
                self._write_failed(exc, what)
            with suppress(OSError):
                os.ftruncate(fd, start)
            self._halt(f"halted: disk took only {written} of {len(data)} bytes for {what}")
        finally:
            os.close(fd)

    # --- the frozen cup ---------------------------------------------------------------------

    def start(self, rules: list[dict], fee_rate: Decimal | str, target: int, starts_ms: int,
              engine_version: str, git_sha: str) -> dict:
        """Freeze the cup into ``cup.json``; refuses when a cup (or a stray event log) is here."""
        self._guard()
        existing = self.load_cup()
        if existing is not None:
            raise CupExists(f"a cup is already here ({existing['id']}); archive it before starting a new one")
        if self.events_path.exists():
            raise CupExists(f"{EVENTS_FILE} is here without a {CUP_FILE}; move it away before starting a cup")
        if not isinstance(rules, list) or not rules or not all(isinstance(rule, dict) for rule in rules):
            raise ValueError("rules must be a non-empty list of rule objects")
        ids = [rule.get("id") for rule in rules]
        if not all(isinstance(rule_id, str) and rule_id for rule_id in ids) or len(set(ids)) != len(ids):
            raise ValueError("every rule needs a unique string id")
        if isinstance(fee_rate, float) or not isinstance(fee_rate, (Decimal, str)):
            raise TypeError("the fee rate is a Decimal or a decimal string, never a float")
        try:
            rate = Decimal(fee_rate)
        except InvalidOperation as exc:
            raise ValueError(f"fee rate {fee_rate!r} is not a decimal") from exc
        if not rate.is_finite() or not 0 <= rate < 1:
            raise ValueError(f"fee rate {fee_rate!r} is not a rate between 0 and 1")
        for name, value in (("target", target), ("starts_ms", starts_ms)):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} must be a positive integer, not {value!r}")
        for name, value in (("engine_version", engine_version), ("git_sha", git_sha)):
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} must be a non-empty string")
        frozen_ms = self._clock()
        sha = rules_sha256(rules)
        stamp = datetime.fromtimestamp(frozen_ms / 1000, tz=UTC).strftime("%Y%m%dT%H%M%SZ")
        cup = {
            "schema": 1, "id": f"{stamp}-{sha[:8]}", "frozen_ms": frozen_ms, "rules": rules,
            "rules_sha256": sha, "fee_rate": str(rate), "target": target, "starts_ms": starts_ms,
            "engine_version": engine_version, "git_sha": git_sha, "root": str(root_of(self.dir)),
        }
        self._write_atomic(self.cup_path, cup, CUP_FILE)
        return cup

    def load_cup(self) -> dict | None:
        try:
            data = retry_held(self.cup_path.read_bytes)
        except FileNotFoundError:
            return None
        try:
            cup = json.loads(data)
        except ValueError as exc:
            raise CupFileCorrupt(f"{self.cup_path} is not JSON: {exc}") from exc
        if (not isinstance(cup, dict) or not _CUP_ID.fullmatch(str(cup.get("id")))
                or not isinstance(cup.get("rules"), list) or not isinstance(cup.get("rules_sha256"), str)):
            raise CupFileCorrupt(f"{self.cup_path} is not a cup")
        return cup

    def verify(self, rules: list[dict]) -> dict:
        """The cup, once *rules* hash to what was frozen at Start (and ``cup.json`` itself still does)."""
        cup = self.load_cup()
        if cup is None:
            raise CupMissing("no cup has been started")
        if rules_sha256(cup["rules"]) != cup["rules_sha256"]:
            raise CupRulesChanged(f"{CUP_FILE} was edited: its rules no longer match the hash frozen at Start")
        sha = rules_sha256(rules)
        if sha != cup["rules_sha256"]:
            raise CupRulesChanged(
                f"the rules changed since Start (frozen {cup['rules_sha256'][:12]}, now {sha[:12]}); "
                "a change of rules means a new cup")
        return cup

    def archive(self) -> Path:
        """Move this cup's files into ``archive/<cup id>/`` so a new cup can start. ``cup.json`` moves
        last, so an interrupted archive still shows a cup and simply runs again."""
        if self.epoch is None:
            raise RuntimeError("this store has no epoch: only the runner that holds the lock archives the cup")
        cup = self.load_cup()
        if cup is None:
            raise CupMissing("no cup to archive")
        target = self.dir / ARCHIVE_DIR / cup["id"]
        mkdir_under_hermes_home(target)
        for name in (EVENTS_FILE, WINDOWS_DIR, PATHS_DIR, CUP_FILE):
            source, destination = self.dir / name, target / name
            if not source.exists():
                continue
            if destination.exists():
                raise FileExistsError(f"{destination} already exists; an archived cup is never overwritten")
            retry_held(lambda: os.replace(source, destination))
        self._by_id, self._by_key, self._indexed_size = None, {}, 0
        return target

    # --- events -----------------------------------------------------------------------------

    def _read_events(self) -> bytes:
        try:
            return retry_held(self.events_path.read_bytes)
        except FileNotFoundError:
            return b""

    def events(self) -> list[dict]:
        """Every complete event in file order; raises :class:`EventsCorrupt` on a bad middle line."""
        return _parse_events(self._read_events())[0]

    def _sync_index(self) -> dict[str, dict]:
        """The id index, re-read when the log's size is not the size this store left it at (first use,
        or another writer); a torn tail is cut off before anything is appended after it."""
        try:
            size = os.stat(self.events_path).st_size
        except FileNotFoundError:
            size = 0
        if self._by_id is not None and size == self._indexed_size:
            return self._by_id
        data = self._read_events()
        events, complete = _parse_events(data)
        if complete != len(data):
            try:
                os.truncate(self.events_path, complete)
            except OSError as exc:
                self._write_failed(exc, EVENTS_FILE)
        by_id: dict[str, dict] = {}
        self._by_key = {}
        for event in events:
            by_id.setdefault(event["id"], event)
            self._by_key.setdefault(_event_key(event), []).append(event)
        self._by_id, self._indexed_size = by_id, complete
        return by_id

    def append(self, event: dict) -> dict:
        """Store *event* with ``id``, ``epoch`` and (when absent) ``ts_ms``; returns the stored event.

        The id is ``<window>|<strategy or ->|<kind>|<n>``, n counting the events of that kind already
        stored for the window and strategy. An event whose fields equal one already stored under the
        same window, strategy and kind IS that event: nothing is written and the stored one returns.
        """
        payload = _checked_payload(event)
        self._guard()
        by_id = self._sync_index()
        key = _event_key(payload)
        siblings = self._by_key.get(key, [])
        claimed = event.get("id")
        if claimed is not None and claimed in by_id and _payload(by_id[claimed]) != payload:
            raise EventConflict(f"event {claimed} is already stored with other fields")
        for stored in siblings:
            if _payload(stored) == payload:
                return dict(stored)
        event_id = f"{key[0]}|{key[1]}|{key[2]}|{len(siblings)}"
        if claimed is not None and claimed != event_id:
            raise EventConflict(f"event claims id {claimed} but the next {key[2]} here is {event_id}")
        ts_ms = event.get("ts_ms")
        stored = {"id": event_id, **payload, "epoch": self.epoch, "ts_ms": self._clock() if ts_ms is None else ts_ms}
        self._indexed_size = self._append_bytes(self.events_path, _dumps(stored) + b"\n", EVENTS_FILE)
        by_id[event_id] = stored
        self._by_key.setdefault(key, []).append(stored)
        return dict(stored)

    # --- windows and paths ------------------------------------------------------------------

    def write_window(self, window_id: str, summary: dict) -> Path:
        path = self.window_path(window_id)
        self._guard()
        self._write_atomic(path, summary, f"{WINDOWS_DIR}/{path.name}")
        return path

    def append_path(self, window_id: str, row: dict) -> None:
        plain = self.path_file(window_id)
        if self.path_file(window_id, packed=True).exists():
            raise ValueError(f"the path of {window_id} is already closed")
        self._guard()
        self._append_bytes(plain, _dumps(row) + b"\n", f"{PATHS_DIR}/{plain.name}")

    def close_path(self, window_id: str) -> Path | None:
        """Gzip the finished path and remove the plain file; the ``.gz`` path, or None when the window
        never had a path row."""
        plain, packed = self.path_file(window_id), self.path_file(window_id, packed=True)
        self._guard()
        if not plain.exists():
            return packed if packed.exists() else None
        try:
            durable_write_bytes(packed, gzip.compress(plain.read_bytes(), mtime=0))
            retry_held(plain.unlink)
        except OSError as exc:
            self._write_failed(exc, f"{PATHS_DIR}/{packed.name}")
        return packed

    # --- control channel --------------------------------------------------------------------

    def read_control(self) -> dict | None:
        try:
            data = retry_held(self.control_path.read_bytes)
        except FileNotFoundError:
            return None
        try:
            control = json.loads(data)
        except ValueError as exc:
            raise CupFileCorrupt(f"{self.control_path} is not JSON: {exc}") from exc
        if (not isinstance(control, dict) or control.get("command") not in CONTROL_COMMANDS
                or not isinstance(control.get("seq"), int)):
            raise CupFileCorrupt(f"{self.control_path} is not a control record")
        return control

    def write_control(self, command: str, seq: int) -> dict:
        """Post *command* for the runner. *seq* must be past the current one so the runner, which acts
        on each new seq once, never misses or repeats a command. Not halted by the disk guard: pause
        must reach a runner that has halted."""
        if command not in CONTROL_COMMANDS:
            raise ValueError(f"control command {command!r} is not one of {', '.join(CONTROL_COMMANDS)}")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            raise ValueError(f"control seq must be a positive integer, not {seq!r}")
        current = self.read_control()
        if current is not None and seq <= current["seq"]:
            raise ValueError(f"control seq {seq} is not after the current {current['seq']}")
        record = {"command": command, "seq": seq, "ts_ms": self._clock()}
        mkdir_under_hermes_home(self.dir)
        durable_write_bytes(self.control_path, _dumps(record))
        return record
