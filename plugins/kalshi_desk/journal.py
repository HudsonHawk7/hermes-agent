"""The live order journal: one JSON line per event, appended and fsynced, under the owner's home.

It is what makes "one client order id, sent at most once" survive a retry, a second request and a restart:
the "sending" line is on disk before a byte goes to Kalshi, and any id already in the file is refused. It is
also what the per-day dollar cap counts. It never holds key material.

``locked()`` serializes the check-then-send window across threads and processes (the dashboard and a plugin
host can both serve the desk), with the same byte-range lock ``agent/vault_store.py`` uses.
"""
from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager, suppress

from .errors import KalshiError

msvcrt = None
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    with suppress(ImportError):
        import msvcrt

STATES_THAT_SPEND = frozenset({"sending", "accepted", "unknown"})
_THREAD_LOCK = threading.Lock()


def damaged_message(path, number, whole_rows):
    last = next((row.get("at") for row in reversed(whole_rows) if row.get("at")), None)
    around = f"around {last}" if last else "today"
    return (f"JOURNAL DAMAGED: line {number} of {path} is not a whole entry, most likely from a crash while it was "
            f"being written. No live order is sent until a person repairs it. To repair: 1) on Kalshi, check open "
            f"orders and fills from {around}; 2) remove only the damaged line from the file. The desk counts today's "
            f"dollars and used client order ids from this file, so an order the damaged line held is no longer "
            f"counted against the daily cap.")


class Journal:
    def __init__(self, directory):
        self._dir = directory
        self._path = directory / "orders.jsonl"
        self._lock_path = directory / ".orders.lock"

    def _ensure_dir(self):
        from hermes_dir_acl import make_user_dir
        make_user_dir(self._dir, mode=0o700, parents=True, exist_ok=True)

    @contextmanager
    def locked(self):
        with _THREAD_LOCK:
            self._ensure_dir()
            if msvcrt and (not self._lock_path.exists() or self._lock_path.stat().st_size == 0):
                self._lock_path.write_text(" ", encoding="utf-8")  # msvcrt locks a byte range: it must exist
            with open(self._lock_path, "r+" if msvcrt else "a+", encoding="utf-8") as fd:
                try:
                    if fcntl:
                        fcntl.flock(fd, fcntl.LOCK_EX)
                    elif msvcrt:
                        fd.seek(0)
                        msvcrt.locking(fd.fileno(), msvcrt.LK_LOCK, 1)  # retries for about 10 s, then OSError
                except OSError:
                    raise KalshiError(503, "JOURNAL BUSY: another live order from this desk is still being sent "
                                           "(the journal lock did not free in time). Nothing was sent; try again "
                                           "in a moment.", field="journal") from None
                try:
                    yield
                finally:
                    with suppress(OSError):
                        if fcntl:
                            fcntl.flock(fd, fcntl.LOCK_UN)
                        elif msvcrt:
                            fd.seek(0)
                            msvcrt.locking(fd.fileno(), msvcrt.LK_UNLCK, 1)

    def rows(self):
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise KalshiError(500, f"the live order journal cannot be read ({type(exc).__name__}); nothing is sent "
                                   "until it can", field="journal") from None
        rows = []
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                row = None
            if not isinstance(row, dict):
                # a torn line from a crash mid-append may be a send that happened: refuse until a person looks
                raise KalshiError(500, damaged_message(self._path, number, rows), field="journal_damaged")
            rows.append(row)
        return rows

    def append(self, row):
        """One whole line. If the file ends mid-line (a crash tore the last append), this row starts a new line,
        so removing the damaged line, the repair ``damaged_message`` names, never deletes it too."""
        self._ensure_dir()
        line = (json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
        with open(self._path, "a+b") as fd:
            end = fd.seek(0, os.SEEK_END)
            if end:
                fd.seek(end - 1)
                if fd.read(1) != b"\n":
                    line = b"\n" + line
            fd.write(line)  # append mode: always lands at the end, whatever was read
            fd.flush()
            os.fsync(fd.fileno())

    def orders(self):
        """Each create the desk ever journaled, folded to its latest state, by client order id."""
        found = {}
        for row in self.rows():
            if row.get("kind") != "create" or not row.get("client_order_id"):
                continue
            cid = row["client_order_id"]
            found[cid] = {**found.get(cid, {}), **row}
        return found

    def used(self, client_order_id):
        return client_order_id in self.orders()

    def spent_cents(self, day):
        return sum(int(order.get("cost_cents") or 0) for order in self.orders().values()
                   if order.get("day") == day and order.get("state") in STATES_THAT_SPEND)
