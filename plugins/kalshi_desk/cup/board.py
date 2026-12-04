"""``standings.json``: the cup's tables, worked out by the runner on its own worker thread and written atomically.

One standings run over 100 windows and every rule takes seconds (the bootstrap ranges and the reality check), so
neither a route nor the runner's per-second tick ever runs it. The runner asks for a run once at start, after a
restart, after every window close and when a window is scored or voided; the worker runs one at a time, and
requests that arrive while it works fold into one more run over the newest log. Routes read the file only, and
say when it is behind the runner's own counts.
"""
from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import sys
import threading
import time
from pathlib import Path

from hermes_constants import mkdir_under_hermes_home
from pm.filesystem import durable_write_bytes, retry_held

from . import rules as rules_mod, standings as standings_mod
from .lock import now_ms
from .store import CupStore

logger = logging.getLogger(__name__)

STANDINGS_FILE = "standings.json"
THREAD_NAME = "kalshi-cup-standings"
TABLES = {"combined": "overall", "m15": "m15", "hourly": "hourly"}
LEADER_MIN_TRADES = standings_mod.LEADER_MIN_TRADES


def tally(events) -> dict:
    """What the log says about its windows, cheaply: ``scored`` (settled and not voided for everyone, the number a
    standings run counts), ``closed`` and ``in_flight`` among admitted windows, and one line per window."""
    windows: dict[str, dict] = {}
    for event in events:
        kind, window_id = event["kind"], event.get("window")
        if kind == "window_open":
            windows.setdefault(window_id, {
                "id": window_id, "family": event["family"], "n": event.get("n"), "opens_ms": event["opens_ms"],
                "closes_ms": event["closes_ms"], "closed": False, "settled": False, "void": None})
            continue
        window = windows.get(window_id)
        if window is None:
            continue
        if kind == "window_close":
            window["closed"] = True
        elif kind == "settle":
            window["settled"] = True
        elif kind == "void" and event.get("strategy") is None and window["void"] is None:
            window["void"] = event.get("reason")
    listed = sorted(windows.values(), key=lambda item: (item["closes_ms"], item["family"] != "m15", item["id"]))
    for window in listed:
        window["scored"] = window["settled"] and window["void"] is None
    admitted = [window for window in listed if window["n"] is not None]
    return {
        "scored": sum(1 for window in listed if window["scored"]),
        "closed": sum(1 for window in admitted if window["closed"]),
        "in_flight": sum(1 for window in admitted if not window["scored"] and window["void"] is None),
        "windows": listed,
    }


def _mean(row):
    value = row.get("net_per_contract_cc")
    return -math.inf if value is None else value


def mark_standing(rows: list[dict], verdict: dict) -> list[dict]:
    """Each row with ``standing`` (a code) and ``standing_text`` (the words the widget shows), judged against the
    best luck control of the same table by net per contract per window, and ``best_luck`` on that control.

    Only the table's own verdict names a leader; a rule ahead of luck without it is "not proven yet"."""
    controls = [row for row in rows if row["control"] and row["windows"]]
    best = max(controls, key=lambda row: (_mean(row), row["id"])) if controls else None
    bar = _mean(best) if best is not None else None
    leader = verdict.get("leader") if verdict.get("state") == "leader" else None
    marked = []
    for row in rows:
        if row["control"]:
            code, text = "luck", "best luck control" if row is best else "luck control"
        elif not row["trades"]:
            code, text = "did_not_trade", "did not trade yet"
        elif row["id"] == leader:
            code, text = "leading", "leading"
        elif bar is None:
            code, text = "unmeasured", "not compared yet: no luck control has a counted window"
        elif _mean(row) > bar:
            code = "ahead"
            text = (f"ahead but not proven yet (needs {LEADER_MIN_TRADES} traded windows)"
                    if row["trades"] < LEADER_MIN_TRADES else "ahead but not proven yet (the luck test has not cleared it)")
        elif row["net_cc"] < 0:
            code, text = "behind", "behind"
        else:
            code, text = "no_better_than_luck", "no better than luck so far"
        marked.append(dict(row, standing=code, standing_text=text, best_luck=row is best))
    return marked


THREAD_PRIORITY_BELOW_NORMAL = -1
THREAD_PRIORITY_ERROR_RETURN = 0x7FFFFFFF
LINUX_NICE_STEP = 5


@contextlib.contextmanager
def below_normal():
    """Run the block with this thread below normal scheduling priority, where Python can ask for it without a new
    package; yields what was done, in words, or None.

    Windows: ``SetThreadPriority`` on the current thread, put back after the block. Linux: the thread's nice value
    raised by ``LINUX_NICE_STEP`` (``setpriority`` on the thread id changes that thread only); a thread without
    privilege cannot lower it again, so it stays raised until the thread ends, and the standings worker's thread
    ends when its runs are done. Anywhere else the block runs at normal priority."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentThread.restype = wintypes.HANDLE
            kernel32.GetThreadPriority.argtypes = (wintypes.HANDLE,)
            kernel32.GetThreadPriority.restype = ctypes.c_int
            kernel32.SetThreadPriority.argtypes = (wintypes.HANDLE, ctypes.c_int)
            kernel32.SetThreadPriority.restype = wintypes.BOOL
            handle = kernel32.GetCurrentThread()
            before = kernel32.GetThreadPriority(handle)
            lowered = before != THREAD_PRIORITY_ERROR_RETURN and kernel32.SetThreadPriority(
                handle, THREAD_PRIORITY_BELOW_NORMAL)
            problem = None if lowered else f"Windows error {ctypes.get_last_error()}"
        except (OSError, AttributeError) as exc:
            problem = str(exc)
        if problem:
            logger.warning("Kalshi Cup: the standings thread runs at normal priority (%s)", problem)
            yield None
            return
        try:
            yield "below normal"
        finally:
            kernel32.SetThreadPriority(handle, before)
        return
    if sys.platform.startswith("linux"):
        try:
            thread_id = threading.get_native_id()
            os.setpriority(os.PRIO_PROCESS, thread_id, os.getpriority(os.PRIO_PROCESS, thread_id) + LINUX_NICE_STEP)
        except OSError as exc:
            logger.warning("Kalshi Cup: the standings thread runs at normal priority (%s)", exc)
            yield None
            return
        yield f"nice +{LINUX_NICE_STEP}"
        return
    yield None


def _default_compute(events, cup):
    return standings_mod.standings(events, cup["rules"], says=rules_mod.says, target=cup["target"])


class Board:
    """The worker that writes ``standings.json`` for one cup folder.

    *thread_factory* makes the worker thread (``(target, name) -> thread``); *fence* is asked before the write so
    a runner that lost the lock never writes; *compute* is ``(events, cup) -> standings``."""

    def __init__(self, folder: Path, *, thread_factory, fence=None, clock=now_ms, compute=None,
                 timer=time.perf_counter, priority=below_normal):
        self.dir = Path(folder)
        self._priority = priority
        self.priority: str | None = None
        self._thread_factory = thread_factory
        self._fence = fence
        self._clock = clock
        self._compute = compute or _default_compute
        self._timer = timer
        self._lock = threading.Lock()
        self._wanted = 0
        self._done = 0
        self._busy = False
        self.last: dict | None = None
        self.error: str | None = None

    @property
    def path(self) -> Path:
        return self.dir / STANDINGS_FILE

    def view(self) -> dict:
        """For ``now.json``: the newest file this worker wrote and whether a run is waiting or working."""
        with self._lock:
            pending = self._busy or self._done < self._wanted
        last = self.last or {}
        return {"ts_ms": last.get("ts_ms"), "as_of_window": last.get("scored"), "ms": last.get("standings_ms"),
                "busy": pending, "error": self.error}

    def request(self) -> None:
        """Ask for a run over the newest log. Returns at once; never computes on the caller's thread."""
        with self._lock:
            self._wanted += 1
            if self._busy:
                return
            self._busy = True
        try:
            if self._thread_factory is None:
                raise RuntimeError("the runner was given no thread to work out the standings on")
            self._thread_factory(self._drain, THREAD_NAME).start()
        except Exception as exc:
            with self._lock:
                self._busy = False
                self._done = self._wanted
            self.error = f"The standings could not be started: {exc}"
            logger.exception("Kalshi Cup: the standings worker did not start")

    def _drain(self) -> None:
        # One run is seconds of CPU on a machine someone is working on: the worker yields to everything else.
        with self._priority() as applied:
            self.priority = applied
            while True:
                with self._lock:
                    if self._done >= self._wanted:
                        self._busy = False
                        return
                    seq = self._wanted
                try:
                    self.write_once(seq)
                except Exception as exc:
                    self.error = f"The standings could not be worked out: {exc}"
                    logger.exception("Kalshi Cup: the standings run failed")
                with self._lock:
                    self._done = max(self._done, seq)

    def write_once(self, seq: int = 0) -> dict | None:
        """One run: read the cup and its log, work out the tables, write the file atomically. None when fenced or
        when no cup is here."""
        store = CupStore(self.dir, None)
        began = self._timer()
        cup = store.load_cup()
        if cup is None:
            return None
        events = store.events()
        counts = tally(events)
        result = self._compute(events, cup)
        spent_ms = round((self._timer() - began) * 1000)
        verdicts = {name: result["verdicts"][source] for name, source in TABLES.items()}
        body = {
            "cup_id": cup["id"], "seq": seq, "ts_ms": self._clock(), "standings_ms": spent_ms,
            "scored": counts["scored"], "closed": counts["closed"], "in_flight": counts["in_flight"],
            "windows": counts["windows"], "target": result["target"], "valid_windows": result["valid_windows"],
            "table_windows": {name: result["table_windows"][source] for name, source in TABLES.items()},
            "tables": {name: mark_standing(result["tables"][source], verdicts[name]) for name, source in TABLES.items()},
            "verdicts": verdicts, "verdict": verdicts["combined"], "void_rate_by_hour": result["void_rate_by_hour"],
        }
        if self._fence is not None and self._fence():
            logger.info("Kalshi Cup: the standings run finished after this runner lost the lock; not written")
            return None
        mkdir_under_hermes_home(self.dir)
        durable_write_bytes(self.path, json.dumps(body, separators=(",", ":"), allow_nan=False).encode("utf-8"))
        self.last = body
        self.error = None
        logger.info("Kalshi Cup standings written: %s windows scored, %s ms", counts["scored"], spent_ms)
        return body


def read(folder: Path) -> dict | None:
    """``standings.json`` as written, or None when there is none yet."""
    try:
        data = retry_held((Path(folder) / STANDINGS_FILE).read_bytes)
    except FileNotFoundError:
        return None
    return json.loads(data)
