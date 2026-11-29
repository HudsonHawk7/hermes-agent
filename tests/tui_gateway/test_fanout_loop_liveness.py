"""A stalled Thread.start must not freeze the gateway event loop on fanout.write.

11/28 20:41: ``FanoutTransport.write`` called ``Thread.start`` (name ``tui-fanout``)
on the event-loop thread for every worker tool event. ``start()`` blocked
under tight Windows commit, the loop missed 3 liveness probes, and
``shutdown_watchdog`` exited 75.

``write`` may be called N times from the loop. It must never call
``Thread.start`` on that thread. One long-lived drain thread is reused,
and ``write`` returns while that drain is busy (or while ``start`` itself
is stalled on the spawner).
"""

from __future__ import annotations

import asyncio
import threading

from tests.waiting import wait_until
from tui_gateway.transport import FanoutTransport

# Compressed liveness interval. Production watchdog is 10s; the contract is the same.
_PROBE_TIMEOUT_S = 0.3
_START_BLOCK_S = 1.0
_N_WRITES = 8


class _SyncPeer:
    """Records frames. ``release`` held clear makes ``write`` block the drain."""

    def __init__(self) -> None:
        self.frames: list[dict] = []
        self.release = threading.Event()
        self.release.set()
        self.entered = threading.Event()

    def write(self, obj: dict) -> bool:
        self.entered.set()
        assert self.release.wait(30), "drain write was never released"
        self.frames.append(obj)
        return True

    def close(self) -> None:
        return None


def _frame(n: int) -> dict:
    return {"jsonrpc": "2.0", "method": "event", "params": {"n": n}}


def _idle(fanout: FanoutTransport) -> bool:
    with fanout._lock:
        return not any(peer.writing for peer in fanout._peers)


def test_fanout_write_on_the_loop_never_starts_a_thread(monkeypatch):
    assert _START_BLOCK_S > _PROBE_TIMEOUT_S

    start_entered = threading.Event()
    release_start = threading.Event()
    callers: list[int] = []
    real_start = threading.Thread.start

    def blocking_start(self):
        if (self.name or "") == "tui-fanout":
            callers.append(threading.get_ident())
            start_entered.set()
            assert release_start.wait(30), "Thread.start was never released"
        return real_start(self)

    monkeypatch.setattr(threading.Thread, "start", blocking_start)

    peer = _SyncPeer()
    fanout = FanoutTransport(peer)
    loop_ready = threading.Event()
    loop_holder: dict = {}

    def run_loop():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop_holder["loop"] = loop
        loop_holder["ident"] = threading.get_ident()
        loop_ready.set()
        loop.run_forever()

    loop_thread = threading.Thread(target=run_loop, name="fanout-liveness-loop", daemon=True)
    loop_thread.start()
    assert loop_ready.wait(5), "test event loop never started"
    loop = loop_holder["loop"]
    loop_ident = loop_holder["ident"]

    done = threading.Event()

    def do_writes():
        try:
            for n in range(_N_WRITES):
                fanout.write(_frame(n))
        finally:
            done.set()

    try:
        loop.call_soon_threadsafe(do_writes)
        returned = done.wait(_PROBE_TIMEOUT_S)
        assert loop_ident not in callers, (
            "fanout.write called Thread.start on the event loop "
            "(the 11/28 20:41 gateway freeze)"
        )
        assert returned, (
            "fanout.write did not return while Thread.start was stalled"
        )
        probe = threading.Event()
        loop.call_soon_threadsafe(probe.set)
        assert probe.wait(_PROBE_TIMEOUT_S), (
            "event loop missed a liveness probe while Thread.start blocked "
            f"longer than {_PROBE_TIMEOUT_S}s (the 11/28 gateway freeze)"
        )
    finally:
        release_start.set()
        done.wait(5)
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(5)


def test_one_drain_thread_is_reused_and_write_stays_bounded(monkeypatch):
    started: list[threading.Thread] = []
    real_start = threading.Thread.start

    def counting_start(self):
        if (self.name or "") == "tui-fanout":
            started.append(self)
        return real_start(self)

    monkeypatch.setattr(threading.Thread, "start", counting_start)

    peer = _SyncPeer()
    # Hold the first drain inside transport.write so a busy drain is the case
    # the loop must not wait on.
    peer.release.clear()
    fanout = FanoutTransport(peer)

    first = time_write(fanout, 0)
    assert first < _PROBE_TIMEOUT_S, (
        f"fanout.write blocked for {first:.3f}s while the drain was busy"
    )
    assert peer.entered.wait(5), "the drain never reached the peer"
    for n in range(1, _N_WRITES):
        elapsed = time_write(fanout, n)
        assert elapsed < _PROBE_TIMEOUT_S, (
            f"write {n} blocked for {elapsed:.3f}s while the drain was busy"
        )
    peer.release.set()
    wait_until(
        lambda: len(peer.frames) == _N_WRITES and _idle(fanout),
        timeout=10,
        what="the busy drain delivered and parked",
    )
    for n in range(_N_WRITES, _N_WRITES * 2):
        fanout.write(_frame(n))
        wait_until(
            lambda n=n: len(peer.frames) > n and _idle(fanout),
            timeout=10,
            what=f"frame {n} delivered on the reused drain",
        )
    assert len(started) == 1, (
        f"started {len(started)} tui-fanout threads for {_N_WRITES * 2} writes; "
        "one drain thread must be reused"
    )


def time_write(fanout: FanoutTransport, n: int) -> float:
    import time

    began = time.monotonic()
    fanout.write(_frame(n))
    return time.monotonic() - began
