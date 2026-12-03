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
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                elif msvcrt:
                    fd.seek(0)
                    msvcrt.locking(fd.fileno(), msvcrt.LK_LOCK, 1)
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
                # a torn last line from a crash mid-append is still a send that may have happened: refuse
                raise KalshiError(500, f"the live order journal has a damaged line ({number}); nothing is sent "
                                       "until it is looked at", field="journal") from None
            if isinstance(row, dict):
                rows.append(row)
        return rows

    def append(self, row):
        self._ensure_dir()
        line = json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n"
        with open(self._path, "a", encoding="utf-8") as fd:
            fd.write(line)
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
