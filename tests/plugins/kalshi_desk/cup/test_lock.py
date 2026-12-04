"""The Cup runner lock across real processes, and the owner fence with an injected clock."""
from __future__ import annotations

import multiprocessing
import os
from pathlib import Path

import pytest

from plugins.kalshi_desk.cup.lock import (
    HEARTBEAT_STALE_MS,
    LOCK_FILE,
    OWNER_FILE,
    OwnerFileError,
    RunnerLock,
    cup_dir,
    root_of,
)

_WAIT_S = 60


def _hold(directory: str, results, release) -> None:
    """A runner process: try the lock, report, and hold it until *release* is set or it is killed."""
    lock = RunnerLock(Path(directory))
    acquired = lock.try_acquire()
    results.put(("acquired", os.getpid(), acquired))
    if acquired:
        release.wait(_WAIT_S)
        lock.release()
        results.put(("released", os.getpid(), True))


class _Clock:
    def __init__(self, now: int) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


def _spawn(context, directory: Path, results):
    release = context.Event()
    process = context.Process(target=_hold, args=(str(directory), results, release))
    process.start()
    return process, release


def test_cup_dir_is_under_the_default_root_not_the_profile_home(tmp_path, monkeypatch):
    import hermes_constants

    root = hermes_constants.get_default_hermes_root()
    monkeypatch.setenv("HERMES_HOME", str(root / "profiles" / "other"))

    assert cup_dir() == root / "plugin-data" / "kalshi_desk" / "cup"
    assert cup_dir(tmp_path) == tmp_path / "plugin-data" / "kalshi_desk" / "cup"
    assert root_of(cup_dir(tmp_path)) == tmp_path
    with pytest.raises(ValueError, match="not a cup folder"):
        root_of(tmp_path / "elsewhere")


def test_only_one_process_holds_it_and_a_killed_owner_hands_it_over(tmp_path):
    directory = cup_dir(tmp_path)
    context = multiprocessing.get_context("spawn")
    results = context.Queue()

    owner, _ = _spawn(context, directory, results)
    assert results.get(timeout=_WAIT_S) == ("acquired", owner.pid, True)

    standby, _ = _spawn(context, directory, results)
    assert results.get(timeout=_WAIT_S) == ("acquired", standby.pid, False)
    standby.join(_WAIT_S)
    assert standby.exitcode == 0

    here = RunnerLock(directory)
    assert here.try_acquire() is False

    owner.kill()
    owner.join(_WAIT_S)
    assert owner.exitcode != 0

    successor, release = _spawn(context, directory, results)
    assert results.get(timeout=_WAIT_S) == ("acquired", successor.pid, True)
    assert here.try_acquire() is False

    release.set()
    assert results.get(timeout=_WAIT_S) == ("released", successor.pid, True)
    successor.join(_WAIT_S)
    assert successor.exitcode == 0

    assert here.try_acquire() is True
    assert here.held
    here.release()
    assert not here.held
    assert here.try_acquire() is True
    here.release()


def test_a_second_handle_in_the_same_process_is_refused(tmp_path):
    first, second = RunnerLock(cup_dir(tmp_path)), RunnerLock(cup_dir(tmp_path))

    assert first.try_acquire() is True
    assert first.try_acquire() is True
    assert second.try_acquire() is False
    first.release()
    assert second.try_acquire() is True
    assert first.try_acquire() is False
    second.release()
    assert (cup_dir(tmp_path) / LOCK_FILE).read_bytes() == b""


def test_owner_record_round_trips_and_only_the_holder_writes_it(tmp_path):
    clock = _Clock(1_000_000)
    lock = RunnerLock(cup_dir(tmp_path), clock=clock)

    assert lock.read_owner() is None
    with pytest.raises(RuntimeError, match="only the lock holder"):
        lock.write_owner(1, 4242, tmp_path)

    assert lock.try_acquire()
    written = lock.write_owner(1, 4242, tmp_path)
    assert written == {"epoch": 1, "pid": 4242, "root": str(tmp_path), "heartbeat_ms": 1_000_000}
    assert lock.read_owner() == written
    lock.release()


def test_fenced_on_an_epoch_change(tmp_path):
    lock = RunnerLock(cup_dir(tmp_path), clock=_Clock(5_000_000))
    assert lock.try_acquire()
    lock.write_owner(1, 100, tmp_path)
    assert lock.fenced(1) is False

    lock.write_owner(2, 200, tmp_path)

    assert lock.fenced(1) is True
    assert lock.fenced(2) is False
    lock.release()


def test_fenced_when_this_object_does_not_hold_the_lock(tmp_path):
    clock = _Clock(5_000_000)
    old, new = RunnerLock(cup_dir(tmp_path), clock=clock), RunnerLock(cup_dir(tmp_path), clock=clock)
    assert old.try_acquire()
    old.write_owner(1, 100, tmp_path)
    old.release()

    assert old.fenced(1) is True

    assert new.try_acquire()
    new.write_owner(1, 100, tmp_path)
    assert new.fenced(1) is False
    assert old.fenced(1) is True
    new.release()


def test_fenced_on_a_stale_heartbeat(tmp_path):
    clock = _Clock(10_000_000)
    lock = RunnerLock(cup_dir(tmp_path), clock=clock)
    assert lock.try_acquire()
    lock.write_owner(3, 300, tmp_path)

    clock.now += HEARTBEAT_STALE_MS
    assert lock.fenced(3) is False
    clock.now += 1
    assert lock.fenced(3) is True

    lock.write_owner(3, 300, tmp_path)
    assert lock.fenced(3) is False
    lock.release()


def test_fenced_when_the_owner_record_is_missing_or_unreadable(tmp_path):
    lock = RunnerLock(cup_dir(tmp_path), clock=_Clock(1))
    assert lock.fenced(1) is True

    assert lock.try_acquire()
    (cup_dir(tmp_path) / OWNER_FILE).write_text("{not json", encoding="utf-8")
    with pytest.raises(OwnerFileError):
        lock.read_owner()
    assert lock.fenced(1) is True
    lock.release()


def test_a_failed_heartbeat_write_fences_until_one_succeeds(tmp_path, monkeypatch):
    from plugins.kalshi_desk.cup import lock as lock_module

    lock = RunnerLock(cup_dir(tmp_path), clock=_Clock(7_000))
    assert lock.try_acquire()
    lock.write_owner(4, 400, tmp_path)

    def disk_full(path, data):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(lock_module, "durable_write_bytes", disk_full)
        with pytest.raises(OSError):
            lock.write_owner(4, 400, tmp_path)
    assert lock.fenced(4) is True

    lock.write_owner(4, 400, tmp_path)
    assert lock.fenced(4) is False
    lock.release()
