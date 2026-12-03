"""The Cup's files in its folder (:func:`cup.lock.cup_dir`).

- ``cup.json``: the frozen cup, written once at Start. Every other runner write needs it present, so
  nothing can land in a folder whose cup is being archived.
- ``events.jsonl``: append-only, one ``os.write`` of one line per event, then fsync. An event's id is
  ``<window>|<strategy or ->|<kind>|<n>``. A caller that names the occurrence ``n`` makes the append
  idempotent: a replay after a restart finds the stored line and writes nothing, so it cannot double
  count. Without ``n`` the store takes the next one and always writes, so a real repeat is never
  lost. A torn last line (a crash mid-write) is ignored and, by the writer, cut off.
- ``windows/<id>.json``: window summaries, replaced atomically.
- ``paths/<id>.jsonl``: the 1 Hz path, gzipped to ``.jsonl.gz`` once the window is over.
- ``control.jsonl``: commands from the routes, one ``{seq, command, ts_ms}`` line each.

Every runner write first asks the fence (when given) and checks the disk. Under 500 MB free, or any
OSError while writing, the store halts: it remembers a plain reason (``halted_reason``), raises
:class:`CupHalted` and leaves no partial line or file behind. The old collector died on exactly that
disk-full write.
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
from pm.filesystem import durable_write_bytes, lock_fd, retry_held, unlock_fd

from .lock import now_ms, root_of

CUP_FILE = "cup.json"
EVENTS_FILE = "events.jsonl"
CONTROL_FILE = "control.jsonl"
CONTROL_LOCK = "control.lock"
CONTROL_LOCK_WAIT_S = 5.0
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
_MOVING = ".moving"
_MB = 1024 * 1024
# ':' cannot appear in a Windows file name, so it becomes '_', which ids may not contain.
_WINDOW_ID = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.:-]{0,126}[A-Za-z0-9])?")
_CUP_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")
_DIGITS = re.compile(r"[0-9]+")
_O_BINARY = getattr(os, "O_BINARY", 0)


class CupHalted(RuntimeError):
    """The store stopped writing; ``reason`` is the sentence the runner shows."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CupExists(RuntimeError):
    """Start was asked for while a cup, an unfinished archive or a stray event log is in the folder."""


class CupMissing(RuntimeError):
    """No cup is running in the folder."""


class CupRulesChanged(RuntimeError):
    """The rules differ from the ones frozen at Start."""


class CupFileCorrupt(ValueError):
    """``cup.json`` or ``control.jsonl`` is not what the store wrote."""


class EventsCorrupt(ValueError):
    """A line of ``events.jsonl`` before the last one is not an event."""


class EventConflict(ValueError):
    """An event names an occurrence the store already has with other fields, or an id that does not fit it."""


class _ShortWrite(OSError):
    """The disk took fewer bytes than one write asked for."""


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


def _complete_lines(data: bytes) -> tuple[list[bytes], int]:
    """The newline-terminated lines of *data* and the bytes they cover; what follows the last newline is
    a torn write."""
    complete = data.rfind(b"\n") + 1
    return data[:complete].split(b"\n")[:-1], complete


def _parse_events(data: bytes) -> tuple[list[dict], int]:
    lines, complete = _complete_lines(data)
    events = []
    for number, raw in enumerate(lines, start=1):
        try:
            event = json.loads(raw)
        except ValueError as exc:
            raise EventsCorrupt(f"{EVENTS_FILE} line {number} is corrupt: {exc}") from exc
        if not isinstance(event, dict) or not isinstance(event.get("id"), str) or event.get("kind") not in EVENT_KINDS:
            raise EventsCorrupt(f"{EVENTS_FILE} line {number} is not a cup event")
        events.append(event)
    return events, complete


def _parse_controls(data: bytes) -> list[dict]:
    records = []
    for number, raw in enumerate(_complete_lines(data)[0], start=1):
        try:
            record = json.loads(raw)
        except ValueError as exc:
            raise CupFileCorrupt(f"{CONTROL_FILE} line {number} is corrupt: {exc}") from exc
        if (not isinstance(record, dict) or record.get("command") not in CONTROL_COMMANDS
                or record.get("seq") != number):
            raise CupFileCorrupt(f"{CONTROL_FILE} line {number} is not control command {number}")
        records.append(record)
    return records


def _cut_torn_tail(path: Path) -> None:
    """Truncate *path* back to its last newline when a crash left a line without one."""
    try:
        with open(path, "rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            if size == 0:
                return
            handle.seek(size - 1)
            if handle.read(1) == b"\n":
                return
            handle.seek(0)
            complete = handle.read().rfind(b"\n") + 1
    except FileNotFoundError:
        return
    os.truncate(path, complete)


def _append_raw(path: Path, data: bytes, fd_write: Callable[[int, bytes], int]) -> int:
    """One write of *data* at the end of *path*, then fsync; the file's new size. A failed or short write
    is cut back to the old size before it raises, so no partial line stays."""
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _O_BINARY, 0o600)
    try:
        start = os.fstat(fd).st_size
        try:
            written = fd_write(fd, data)
            if written != len(data):
                raise _ShortWrite(errno.EIO, f"disk took only {written} of {len(data)} bytes")
            os.fsync(fd)
        except OSError:
            with suppress(OSError):
                os.ftruncate(fd, start)
            raise
        return start + written
    finally:
        os.close(fd)


def _payload(event: dict) -> dict:
    return {key: value for key, value in event.items() if key not in _STORE_OWNED}


def _event_key(payload: dict) -> tuple[str, str, str]:
    return payload.get("window") or "-", payload.get("strategy") or "-", payload["kind"]


def _id_prefix(key: tuple[str, str, str]) -> str:
    return f"{key[0]}|{key[1]}|{key[2]}|"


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
    (a route) reads files and posts control commands only.

    *fence* is asked before every runner write; True raises ``CupHalted("fenced")`` (the runner
    passes ``lambda: lock.fenced(epoch)``). *disk_usage* and *fd_write* stand in for
    ``shutil.disk_usage`` and ``os.write`` so tests can produce a full disk.
    """

    def __init__(self, directory: Path, epoch: int | None, *, clock: Callable[[], int] = now_ms,
                 fence: Callable[[], bool] | None = None, disk_usage: Callable = shutil.disk_usage,
                 fd_write: Callable[[int, bytes], int] = os.write) -> None:
        self.dir = Path(directory)
        self.epoch = epoch
        self.halted_reason: str | None = None
        self._clock = clock
        self._fence = fence
        self._disk_usage = disk_usage
        self._fd_write = fd_write
        self._by_id: dict[str, dict] | None = None
        self._next_n: dict[tuple[str, str, str], int] = {}
        self._indexed_size = 0
        self._checked_paths: set[Path] = set()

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

    # --- disk guard and fence ---------------------------------------------------------------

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
        if isinstance(exc, _ShortWrite):
            self._halt(f"halted: {exc.strerror} for {what}", exc)
        if exc.errno == errno.ENOSPC:
            self._halt(f"halted: disk full while writing {what} ({exc})", exc)
        self._halt(f"halted: disk write failed on {what} ({exc})", exc)

    def _writer(self) -> None:
        if self.epoch is None:
            raise RuntimeError("this store has no epoch: only the runner that holds the lock writes the cup")
        if self._fence is not None and self._fence():
            raise CupHalted("fenced")

    def _guard(self) -> None:
        self._writer()
        if self.halted_reason is not None:
            raise CupHalted(self.halted_reason)
        ok, reason = self.disk_ok()
        if not ok:
            self._halt(reason)

    def _require_cup(self) -> None:
        if not self.cup_path.exists():
            raise CupMissing("no cup is running here: start one (or finish archiving the last) before writing")

    def _write_atomic(self, path: Path, obj, what: str) -> None:
        data = _dumps(obj)
        try:
            mkdir_under_hermes_home(path.parent)
            durable_write_bytes(path, data)
        except OSError as exc:
            self._write_failed(exc, what)

    def _append_bytes(self, path: Path, data: bytes, what: str) -> int:
        try:
            mkdir_under_hermes_home(path.parent)
            return _append_raw(path, data, self._fd_write)
        except OSError as exc:
            self._write_failed(exc, what)

    # --- the frozen cup ---------------------------------------------------------------------

    def start(self, rules: list[dict], fee_rate: Decimal | str, target: int, starts_ms: int,
              engine_version: str, git_sha: str | None, *, extra: dict | None = None) -> dict:
        """Freeze the cup into ``cup.json``; refuses while a cup, an unfinished archive or a stray event
        log is here. *git_sha* is None when the code's commit could not be read. *extra* holds the
        runner's own frozen fields (plain JSON); it cannot replace a field the store writes."""
        self._guard()
        existing = self.load_cup()
        if existing is not None:
            raise CupExists(f"a cup is already here ({existing['id']}); archive it before starting a new one")
        unfinished = self._unfinished_archives()
        if unfinished:
            raise CupExists(f"archiving {unfinished[0].name.removesuffix(_MOVING)} is unfinished; "
                            "run archive again before starting a new cup")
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
        if not isinstance(engine_version, str) or not engine_version:
            raise ValueError("engine_version must be a non-empty string")
        if git_sha is not None and (not isinstance(git_sha, str) or not git_sha):
            raise ValueError("git_sha must be a non-empty string, or None when it could not be read")
        frozen_ms = self._clock()
        sha = rules_sha256(rules)
        stamp = datetime.fromtimestamp(frozen_ms / 1000, tz=UTC).strftime("%Y%m%dT%H%M%SZ")
        cup = {
            "schema": 1, "id": f"{stamp}-{sha[:8]}", "frozen_ms": frozen_ms, "rules": rules,
            "rules_sha256": sha, "fee_rate": str(rate), "target": target, "starts_ms": starts_ms,
            "engine_version": engine_version, "git_sha": git_sha, "root": str(root_of(self.dir)),
        }
        clash = sorted(set(extra or {}) & set(cup))
        if clash:
            raise ValueError(f"extra fields {', '.join(clash)} would replace fields the store writes")
        cup.update(extra or {})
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

    def _unfinished_archives(self) -> list[Path]:
        root = self.dir / ARCHIVE_DIR
        if not root.is_dir():
            return []
        return sorted(path for path in root.iterdir()
                      if path.is_dir() and path.name.endswith(_MOVING)
                      and _CUP_ID.fullmatch(path.name.removesuffix(_MOVING)))

    def archive(self) -> Path:
        """Move this cup's files into ``archive/<cup id>/`` so a new cup can start.

        ``cup.json`` moves first, into ``archive/<cup id>.moving/``, so the folder stops being a running
        cup at once and nothing more can be written to it. The event log, windows and paths follow, and
        the staging folder takes its final name last. Interrupted anywhere, archive simply runs again
        and finishes the move; a cup is never live without its events.
        """
        self._writer()
        root = self.dir / ARCHIVE_DIR
        unfinished = self._unfinished_archives()
        cup = self.load_cup()
        if cup is not None:
            staging = root / f"{cup['id']}{_MOVING}"
            final = root / cup["id"]
            # A staging folder of this same cup without a cup.json is a run cut before its first move.
            others = [path for path in unfinished if path != staging]
            if others or (staging / CUP_FILE).exists():
                raise CupExists(f"a cup is running while archiving {(others or [staging])[0].name} is unfinished")
            if final.exists():
                raise FileExistsError(f"{final} already exists; an archived cup is never overwritten")
            mkdir_under_hermes_home(staging)
            retry_held(lambda: os.replace(self.cup_path, staging / CUP_FILE))
        elif unfinished:
            if len(unfinished) > 1:
                raise RuntimeError(f"more than one unfinished archive: {', '.join(p.name for p in unfinished)}")
            staging = unfinished[0]
            final = root / staging.name.removesuffix(_MOVING)
            if final.exists():
                raise FileExistsError(f"{final} already exists; an archived cup is never overwritten")
        else:
            raise CupMissing("no cup to archive")
        for name in (EVENTS_FILE, WINDOWS_DIR, PATHS_DIR):
            source, destination = self.dir / name, staging / name
            if not source.exists():
                continue
            if destination.exists():
                raise FileExistsError(f"{destination} already exists; {source} was written after archiving began")
            retry_held(lambda: os.replace(source, destination))
        retry_held(lambda: os.replace(staging, final))
        self._by_id, self._next_n, self._indexed_size = None, {}, 0
        self._checked_paths.clear()
        return final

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
        next_n: dict[tuple[str, str, str], int] = {}
        for number, event in enumerate(events, start=1):
            key = _event_key(event)
            prefix = _id_prefix(key)
            occurrence = event["id"].removeprefix(prefix) if event["id"].startswith(prefix) else ""
            if not _DIGITS.fullmatch(occurrence):
                raise EventsCorrupt(f"{EVENTS_FILE} line {number} has id {event['id']!r}, which does not fit its fields")
            by_id.setdefault(event["id"], event)
            next_n[key] = max(next_n.get(key, 0), int(occurrence) + 1)
        self._by_id, self._next_n, self._indexed_size = by_id, next_n, complete
        return by_id

    def append(self, event: dict, n: int | None = None) -> dict:
        """Store *event* with ``id``, ``epoch`` and (when absent) ``ts_ms``; returns the stored event.

        *n* says which occurrence of this kind, for this window and strategy, the event is (from 0); an
        event that carries its ``id`` says the same. When that occurrence is already stored, nothing is
        written and the stored event returns, or :class:`EventConflict` is raised if its fields differ.
        Without *n* the store takes the next occurrence and always writes.
        """
        payload = _checked_payload(event)
        if n is not None and (not isinstance(n, int) or isinstance(n, bool) or n < 0):
            raise ValueError(f"n is an occurrence number from 0, not {n!r}")
        self._guard()
        self._require_cup()
        by_id = self._sync_index()
        key = _event_key(payload)
        prefix = _id_prefix(key)
        claimed = event.get("id")
        if claimed is not None:
            occurrence = claimed.removeprefix(prefix) if isinstance(claimed, str) and claimed.startswith(prefix) else ""
            if not _DIGITS.fullmatch(occurrence) or (n is not None and int(occurrence) != n):
                raise EventConflict(f"event claims id {claimed!r}, which does not fit its fields and n={n}")
            n = int(occurrence)
        if n is None:
            n = self._next_n.get(key, 0)
        event_id = f"{prefix}{n}"
        stored = by_id.get(event_id)
        if stored is not None:
            if _payload(stored) != payload:
                raise EventConflict(f"event {event_id} is already stored with other fields")
            return dict(stored)
        ts_ms = event.get("ts_ms")
        stored = {"id": event_id, **payload, "epoch": self.epoch, "ts_ms": self._clock() if ts_ms is None else ts_ms}
        self._indexed_size = self._append_bytes(self.events_path, _dumps(stored) + b"\n", EVENTS_FILE)
        by_id[event_id] = stored
        self._next_n[key] = max(self._next_n.get(key, 0), n + 1)
        return dict(stored)

    # --- windows and paths ------------------------------------------------------------------

    def write_window(self, window_id: str, summary: dict) -> Path:
        path = self.window_path(window_id)
        self._guard()
        self._require_cup()
        self._write_atomic(path, summary, f"{WINDOWS_DIR}/{path.name}")
        return path

    def append_path(self, window_id: str, row: dict) -> None:
        plain = self.path_file(window_id)
        if self.path_file(window_id, packed=True).exists():
            raise ValueError(f"the path of {window_id} is already closed")
        self._guard()
        self._require_cup()
        what = f"{PATHS_DIR}/{plain.name}"
        if plain not in self._checked_paths:
            try:
                _cut_torn_tail(plain)
            except OSError as exc:
                self._write_failed(exc, what)
            self._checked_paths.add(plain)
        self._append_bytes(plain, _dumps(row) + b"\n", what)

    def close_path(self, window_id: str) -> Path | None:
        """Gzip the finished path (complete rows only) and remove the plain file; the ``.gz`` path, or
        None when the window never had a path row."""
        plain, packed = self.path_file(window_id), self.path_file(window_id, packed=True)
        self._guard()
        self._require_cup()
        if not plain.exists():
            return packed if packed.exists() else None
        try:
            _cut_torn_tail(plain)
            durable_write_bytes(packed, gzip.compress(plain.read_bytes(), mtime=0))
            retry_held(plain.unlink)
        except OSError as exc:
            self._write_failed(exc, f"{PATHS_DIR}/{packed.name}")
        self._checked_paths.discard(plain)
        return packed

    # --- control channel --------------------------------------------------------------------

    def read_controls(self, after: int = 0) -> list[dict]:
        """Every posted command with ``seq`` above *after*, oldest first; the runner applies each seq
        above the last one it applied."""
        try:
            data = retry_held(self.control_path.read_bytes)
        except FileNotFoundError:
            return []
        return [record for record in _parse_controls(data) if record["seq"] > after]

    def write_control(self, command: str) -> dict:
        """Post *command* as the next line of ``control.jsonl``; returns ``{seq, command, ts_ms}``.

        Routes in several processes may post at once, and Windows emulates ``O_APPEND`` as a seek then
        a write, so the seq is taken and the line written under a byte lock on ``control.lock``. Not
        held back by a halted store: a pause must reach a runner that has halted.
        """
        if command not in CONTROL_COMMANDS:
            raise ValueError(f"control command {command!r} is not one of {', '.join(CONTROL_COMMANDS)}")
        mkdir_under_hermes_home(self.dir)
        fd = os.open(self.dir / CONTROL_LOCK, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if not lock_fd(fd, wait=True, timeout=CONTROL_LOCK_WAIT_S):
                raise TimeoutError(f"{CONTROL_LOCK} stayed locked for {CONTROL_LOCK_WAIT_S:.0f} s")
            try:
                _cut_torn_tail(self.control_path)
                record = {"seq": len(self.read_controls()) + 1, "command": command, "ts_ms": self._clock()}
                _append_raw(self.control_path, _dumps(record) + b"\n", self._fd_write)
            finally:
                unlock_fd(fd)
        finally:
            os.close(fd)
        return record
