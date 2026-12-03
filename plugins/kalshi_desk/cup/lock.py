"""One Cup runner per machine.

``runner.lock`` carries a kernel byte lock (``pm.filesystem.lock_fd``) that the OS drops when its
holder dies, killed or not, so there is no pid probing and no stale lock to judge. The file is only
ever locked and never read: Windows byte locks are mandatory, so a read of the locked byte fails.

``owner.json`` names the holder (``epoch``, ``pid``, ``root``, ``heartbeat_ms``). The owner rewrites
it on its heartbeat and re-reads it before each decision: :meth:`RunnerLock.fenced` tells it to stop
writing when another epoch took over or its own heartbeat went stale.
"""
from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import time

from hermes_constants import mkdir_under_hermes_home
from pm.filesystem import durable_write_bytes, lock_fd, retry_held, unlock_fd

LOCK_FILE = "runner.lock"
OWNER_FILE = "owner.json"
HEARTBEAT_STALE_MS = 15_000
_CUP_PARTS = ("plugin-data", "kalshi_desk", "cup")
_OWNER_KEYS = ("epoch", "pid", "root", "heartbeat_ms")


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def cup_dir(root: Path | None = None) -> Path:
    """``<root>/plugin-data/kalshi_desk/cup``. *root* defaults to the default Hermes root, never the
    active profile's home, so every profile's process contends for the same lock."""
    if root is None:
        from hermes_constants import get_default_hermes_root
        root = get_default_hermes_root()
    return Path(root).joinpath(*_CUP_PARTS)


def root_of(directory: Path) -> Path:
    """The Hermes root that :func:`cup_dir` built *directory* from."""
    directory = Path(directory)
    if directory.parts[-len(_CUP_PARTS):] != _CUP_PARTS:
        raise ValueError(f"{directory} is not a cup folder (<root>/{'/'.join(_CUP_PARTS)})")
    return directory.parents[len(_CUP_PARTS) - 1]


class OwnerFileError(ValueError):
    """``owner.json`` exists but is not an owner record."""


class RunnerLock:
    """The machine-wide runner lock in *directory* plus its ``owner.json``.

    A second ``RunnerLock`` on the same folder is refused even inside the same process: the byte lock
    belongs to the descriptor, not the process. *clock* returns UTC milliseconds.
    """

    def __init__(self, directory: Path, *, clock: Callable[[], int] = now_ms) -> None:
        self.dir = Path(directory)
        self._clock = clock
        self._fd: int | None = None
        self._heartbeat_failed = False

    @property
    def held(self) -> bool:
        return self._fd is not None

    def try_acquire(self) -> bool:
        """Take the lock without waiting; True when this object holds it (again)."""
        if self._fd is not None:
            return True
        mkdir_under_hermes_home(self.dir)
        fd = os.open(self.dir / LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            locked = lock_fd(fd, wait=False)
        except BaseException:
            os.close(fd)
            raise
        if not locked:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            unlock_fd(fd)
            os.close(fd)

    def write_owner(self, epoch: int, pid: int, root: Path | str) -> dict:
        """Write the heartbeat atomically. A failed write fences this owner until one succeeds."""
        if self._fd is None:
            raise RuntimeError("only the lock holder writes owner.json")
        record = {"epoch": epoch, "pid": pid, "root": str(root), "heartbeat_ms": self._clock()}
        try:
            durable_write_bytes(self.dir / OWNER_FILE, json.dumps(record).encode("utf-8"))
        except OSError:
            self._heartbeat_failed = True
            raise
        self._heartbeat_failed = False
        return record

    def read_owner(self) -> dict | None:
        """The owner record, or None when no owner has written one."""
        path = self.dir / OWNER_FILE
        try:
            data = retry_held(path.read_bytes)
        except FileNotFoundError:
            return None
        try:
            record = json.loads(data)
        except ValueError as exc:
            raise OwnerFileError(f"{path} is not JSON: {exc}") from exc
        if not isinstance(record, dict) or any(key not in record for key in _OWNER_KEYS):
            raise OwnerFileError(f"{path} lacks one of {', '.join(_OWNER_KEYS)}")
        return record

    def fenced(self, epoch: int) -> bool:
        """True when the owner of *epoch* must stop writing: this object does not hold the lock,
        ``owner.json`` is missing, unreadable or names another epoch, this owner's last heartbeat
        write failed, or its heartbeat is older than 15 s."""
        if self._fd is None or self._heartbeat_failed:
            return True
        try:
            owner = self.read_owner()
        except (OwnerFileError, OSError):
            return True
        if owner is None or owner["epoch"] != epoch:
            return True
        return self._clock() - owner["heartbeat_ms"] > HEARTBEAT_STALE_MS
