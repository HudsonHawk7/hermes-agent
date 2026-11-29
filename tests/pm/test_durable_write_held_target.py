"""A Windows reader holding the target must not turn a config publication into WinError 5.

``hermes plugins enable`` refused with ``cannot recover dependency publication: ...
[WinError 5] Access is denied: '.publish-xxx' -> 'config.yaml'`` while the gateway was
re-reading that file. CPython opens a file for reading without FILE_SHARE_DELETE, so the
atomic rename is refused for as long as any reader holds it (measured: the root
config.yaml is held ~30% of the time in windows of 10-100 ms). A short bounded retry
rides those out; past the budget the refusal names the file that was held.
"""

from __future__ import annotations

import builtins
import errno
import os
import threading

import pytest

from pm import filesystem


def _held(path) -> PermissionError:
    """What ``os.replace`` raises on Windows while a reader holds *path*."""
    error = PermissionError(errno.EACCES, "Access is denied", str(path))
    error.winerror = 5
    return error


def _fast_retry_budget(monkeypatch) -> None:
    monkeypatch.setattr(filesystem, "_HELD_RETRY_DELAYS", (0.0, 0.0, 0.0, 0.0, 0.0))


def test_replace_rides_out_a_held_target(monkeypatch, tmp_path):
    """The rename is retried, so a hold that clears still publishes atomically."""
    target = tmp_path / "config.yaml"
    target.write_bytes(b"before: 1\n")
    real_replace = os.replace
    attempts = {"n": 0}

    def replace_held_twice(source, destination):
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise _held(destination)
        return real_replace(source, destination)

    _fast_retry_budget(monkeypatch)
    monkeypatch.setattr(filesystem.os, "replace", replace_held_twice)

    filesystem.durable_write_bytes(target, b"after: 2\n")

    assert target.read_bytes() == b"after: 2\n"
    assert attempts["n"] == 3
    assert not list(tmp_path.glob(".publish-*")), "the staged temp must not survive"


def test_a_target_held_past_the_budget_refuses_by_name(monkeypatch, tmp_path):
    """A permanent hold still fails, but says which file was held and stays bounded."""
    target = tmp_path / "config.yaml"
    target.write_bytes(b"before: 1\n")
    attempts = {"n": 0}

    def always_held(source, destination):
        attempts["n"] += 1
        raise _held(destination)

    _fast_retry_budget(monkeypatch)
    monkeypatch.setattr(filesystem.os, "replace", always_held)

    with pytest.raises(PermissionError) as refusal:
        filesystem.durable_write_bytes(target, b"after: 2\n")

    assert str(target) in str(refusal.value)
    assert "holds it open" in str(refusal.value)
    assert attempts["n"] == len(filesystem._HELD_RETRY_DELAYS) + 1
    assert target.read_bytes() == b"before: 1\n", "a refused publication leaves the old bytes"
    assert not list(tmp_path.glob(".publish-*"))


def test_a_missing_source_is_not_retried(monkeypatch, tmp_path):
    """Only a hold on the target is transient; anything else fails at once."""
    target = tmp_path / "config.yaml"
    target.write_bytes(b"before: 1\n")
    attempts = {"n": 0}

    def missing_source(source, destination):
        attempts["n"] += 1
        raise FileNotFoundError(errno.ENOENT, "No such file or directory", str(source))

    _fast_retry_budget(monkeypatch)
    monkeypatch.setattr(filesystem.os, "replace", missing_source)

    with pytest.raises(FileNotFoundError):
        filesystem.durable_write_bytes(target, b"after: 2\n")

    assert attempts["n"] == 1
    assert target.read_bytes() == b"before: 1\n"


@pytest.mark.platforms("windows")
def test_durable_write_waits_out_a_real_reader(tmp_path):
    """Live: a plain Python reader holds the file exactly as the gateway's does."""
    target = tmp_path / "config.yaml"
    target.write_bytes(b"before: 1\n")
    reading = threading.Event()
    release = threading.Event()

    def reader():
        with builtins.open(target, "rb"):  # no FILE_SHARE_DELETE, like every CPython read
            reading.set()
            release.wait(10)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert reading.wait(10), "the reader never took the file"
    try:
        threading.Timer(0.4, release.set).start()
        filesystem.durable_write_bytes(target, b"after: 2\n")
    finally:
        release.set()
        thread.join(10)

    assert target.read_bytes() == b"after: 2\n"
