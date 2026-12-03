"""An idle hosted room costs one batched read per worker cycle, and nothing is masked.

The runtime re-plans every room every ``poll_interval_seconds``. On a host with a dozen idle
Group Chats that is about one core all day for no work. These tests hold the replacement to its
contract: a room that is provably unchanged is skipped (no thread, no slot, no store read beyond
the one batched fingerprint), while every reason a room could have changed - a write from
another process, the served roster, a wakeup, age, a lost lease - still forces a full pass.
"""

from __future__ import annotations

import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from gateway import hosted_room_driver as state
from persistence.gateway.hosted_rooms import HostedTaskIdentity, LeaseHeldError
from persistence_assembly import open_persistence, profile_scope
from tui_gateway.hosted_room_driver import HostedRoomBinding, HostedRoomRuntime
from tui_gateway.hosted_room_service import HostedRoomService
from tests.tui_gateway.test_hosted_room_driver_runtime import FakeSessionRPC, RecordingTurnLocks


GATEWAY = "gateway-a"
PROFILE = "ops"
IDLE_ROOMS = 13

# The reads an idle pass makes today; a skipped room must make none of them.
_COUNTED_READS = {
    "hosted_room_driver": (
        "list_tasks", "get_task", "get_task_for_turn", "room_task_summary", "room_change_rows",
        "room_idle_fingerprint"),
    "hosted_rooms": ("get_room", "list_rooms", "room_event_page"),
}


class Clock:
    """A clock the test moves; the worker interval stays real so cycles still arrive fast."""

    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _bindings(store, count: int, *, now: float = 100.0) -> tuple[HostedRoomBinding, ...]:
    bindings = []
    for index in range(count):
        room_id = f"room-{index}"
        store.hosted_rooms.create_room(
            placement="profile", room_id=room_id, name=room_id,
            members=[{"profile": PROFILE, "handle": PROFILE}], authority_gateway_id=GATEWAY, now=now)
        bindings.append(HostedRoomBinding(room_id=room_id, gateway_id=GATEWAY, authority_epoch=1))
    return tuple(bindings)


def _count_reads(store, counts: Counter) -> None:
    """Tally every read the room driver could make, on the store the runtime is handed."""
    for repository_name, verbs in _COUNTED_READS.items():
        repository = getattr(store, repository_name)
        for verb in verbs:
            method = getattr(repository, verb, None)
            if method is None:  # a verb this branch does not have yet
                continue

            def counted(*args, __verb=verb, __method=method, **kwargs):
                counts[__verb] += 1
                return __method(*args, **kwargs)

            setattr(repository, verb, counted)


def _runtime(store, bindings, *, clock, prepare, local_roster=None, **kwargs) -> HostedRoomRuntime:
    options = {}
    if local_roster is not None:
        options["local_roster"] = local_roster
    return HostedRoomRuntime(
        store=store, placement="profile", rooms=list(bindings), rpc=FakeSessionRPC(),
        turn_lock=RecordingTurnLocks(), clock=clock, prepare_room=prepare,
        poll_interval_seconds=kwargs.pop("poll_interval_seconds", 0.01),
        **options, **kwargs)


def _wait_for(predicate, *, timeout: float = 30.0, what: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(f"{what} was not reached before timeout")


def _idle_cycles(runtime: HostedRoomRuntime, count: int) -> None:
    """Let ``count`` worker cycles pass from here, without assuming where the counter stands."""
    target = runtime.status()["cycles"] + count
    _wait_for(lambda: runtime.status()["cycles"] >= target, what=f"{count} worker cycles")


def _wait_clean(runtime: HostedRoomRuntime, room_ids) -> None:
    wanted = tuple(sorted(room_ids))
    _wait_for(lambda: runtime.status()["clean_rooms"] == wanted, what=f"clean {wanted}")


def _identity(room_id: str, task_id: str = "task-1") -> HostedTaskIdentity:
    return HostedTaskIdentity(room_id=room_id, task_id=task_id, thread_id="thread-1", turn_id=f"turn-{task_id}")


def _admit(store, identity: HostedTaskIdentity) -> None:
    state.admit_task(
        store, identity, placement="profile",
        payload={"target_profile": PROFILE, "prompt": "Inspect the release candidate.", "source_event_seq": 1},
        clock=time.time)


def _local_profiles(root: Path):
    """The real ``local_profiles`` roster scan (identity markers, ``.deleted`` tombstones)."""
    return HostedRoomService.local_profiles.__get__(SimpleNamespace(root=root))


def test_idle_room_reads_only_the_fingerprint_across_passes(tmp_path):
    """13 idle rooms: one full pass each, then nothing but the batched fingerprint per cycle."""
    store = open_persistence(profile_scope(home=tmp_path))
    try:
        bindings = _bindings(store, IDLE_ROOMS)
        prepared: list[str] = []
        runtime = _runtime(store, bindings, clock=Clock(),
                           prepare=lambda room: prepared.append(room.room_id) or "idle",
                           max_concurrent_rooms=IDLE_ROOMS)
        counts: Counter = Counter()
        _count_reads(store, counts)
        runtime.start()
        try:
            _wait_clean(runtime, [binding.room_id for binding in bindings])
            assert sorted(prepared) == sorted(binding.room_id for binding in bindings)
            counts.clear()
            _idle_cycles(runtime, 6)
            idle_counts, prepared_during_idle = Counter(counts), len(prepared)
        finally:
            runtime.stop()

        assert prepared_during_idle == IDLE_ROOMS, "an idle room was planned again"
        assert idle_counts["room_idle_fingerprint"] >= 4, "the skipped cycles read no fingerprint at all"
        beyond_fingerprint = {verb: total for verb, total in idle_counts.items()
                              if verb != "room_idle_fingerprint" and total}
        assert beyond_fingerprint == {}, f"an idle pass still read the store: {beyond_fingerprint}"
    finally:
        store.close()


def test_task_queued_by_another_process_is_picked_up_within_one_poll(tmp_path):
    """A write from a second process reaches the room through the poll, with no ``wakeup()``."""
    store = open_persistence(profile_scope(home=tmp_path))
    other = open_persistence(profile_scope(home=tmp_path))
    try:
        binding = _bindings(store, 1)[0]
        prepared: list[str] = []
        runtime = _runtime(store, (binding,), clock=Clock(),
                           prepare=lambda room: prepared.append(room.room_id) or "idle",
                           local_roster=lambda: ("default", PROFILE))
        runtime.start()
        try:
            _wait_clean(runtime, [binding.room_id])
            assert prepared == [binding.room_id]
            identity = _identity(binding.room_id)
            _admit(other, identity)  # no runtime.wakeup() anywhere in this process
            _wait_for(lambda: state.get_task(store, identity, placement="profile")["status"] == "settled",
                      what="the queued task to run")
            assert len(prepared) > 1, "the room never re-planned after another process queued a task"
        finally:
            runtime.stop()
    finally:
        other.close()
        store.close()


@pytest.mark.parametrize("change", ["profile_identity_marker", "profile_deleted_tombstone", "wakeup", "age"])
def test_skip_never_masks_time_and_out_of_fingerprint_state(tmp_path, change):
    """Every reason outside the fingerprint still buys a full pass."""
    store = open_persistence(profile_scope(home=tmp_path))
    try:
        binding = _bindings(store, 1)[0]
        clock = Clock()
        roster_root = tmp_path / "roster"
        (roster_root / "profiles" / PROFILE).mkdir(parents=True)
        prepared: list[str] = []
        runtime = _runtime(store, (binding,), clock=clock,
                           prepare=lambda room: prepared.append(room.room_id) or "idle",
                           local_roster=_local_profiles(roster_root))
        runtime.start()
        try:
            _wait_clean(runtime, [binding.room_id])
            assert prepared == [binding.room_id], "the first pass did not run"
            _idle_cycles(runtime, 3)
            assert prepared == [binding.room_id], "an unchanged idle room was re-planned"
            expected = 2

            if change == "profile_identity_marker":
                # A profile directory with an identity marker joins the served roster.
                (roster_root / "profiles" / PROFILE / "config.yaml").write_text("", encoding="utf-8")
            elif change == "profile_deleted_tombstone":
                (roster_root / "profiles" / PROFILE / "config.yaml").write_text("", encoding="utf-8")
                _wait_for(lambda: len(prepared) == 2, what="a full pass for the new served profile")
                (roster_root / "profiles" / ".deleted").mkdir()
                (roster_root / "profiles" / ".deleted" / PROFILE).write_text("", encoding="utf-8")
                expected = 3
            elif change == "wakeup":
                runtime.wakeup()
            else:
                clock.advance(61.0)

            _wait_for(lambda: len(prepared) == expected, what=f"a full pass for the {change} change")
            _idle_cycles(runtime, 3)
            assert len(prepared) == expected, f"a {change} change was masked by the idle skip"
        finally:
            runtime.stop()
    finally:
        store.close()


def test_idle_lease_is_renewed_across_skipped_cycles(tmp_path):
    """A skipped room still renews its lease, so an idle room is never silently released."""
    store = open_persistence(profile_scope(home=tmp_path))
    try:
        binding = _bindings(store, 1)[0]
        clock = Clock()
        prepared: list[str] = []
        runtime = _runtime(store, (binding,), clock=clock,
                           prepare=lambda room: prepared.append(room.room_id) or "idle",
                           lease_ttl_seconds=30.0)
        runtime.start()
        try:
            _wait_clean(runtime, [binding.room_id])
            for _ in range(7):  # 100 s -> 135 s, past the first lease's own 130 s expiry
                clock.advance(5.0)
                _idle_cycles(runtime, 2)
            assert prepared == [binding.room_id], "the lease duty re-planned a clean room"
            with pytest.raises(LeaseHeldError):
                state.acquire_lease(
                    store, placement="profile", room_id=binding.room_id, gateway_id=GATEWAY,
                    authority_epoch=1, process_generation="another-process", ttl_seconds=30.0, clock=clock)
        finally:
            runtime.stop()
    finally:
        store.close()


def test_stale_lease_forces_a_full_pass(tmp_path):
    """A lease that lapsed under the room drops the clean record and re-plans in that cycle."""
    store = open_persistence(profile_scope(home=tmp_path))
    try:
        binding = _bindings(store, 1)[0]
        clock = Clock()
        prepared: list[str] = []
        runtime = _runtime(store, (binding,), clock=clock,
                           prepare=lambda room: prepared.append(room.room_id) or "idle",
                           lease_ttl_seconds=30.0)
        runtime.start()
        try:
            _wait_clean(runtime, [binding.room_id])
            assert prepared == [binding.room_id]
            clock.advance(31.0)  # past the lease's expiry, still inside the 60 s full-pass age
            _wait_for(lambda: len(prepared) >= 2, what="a full pass after the lease lapsed")
            _idle_cycles(runtime, 4)
            assert len(prepared) >= 2, "a lapsed lease was masked by the idle skip"
            with pytest.raises(LeaseHeldError):
                state.acquire_lease(
                    store, placement="profile", room_id=binding.room_id, gateway_id=GATEWAY,
                    authority_epoch=1, process_generation="another-process", ttl_seconds=30.0, clock=clock)
        finally:
            runtime.stop()
    finally:
        store.close()


def test_fingerprint_read_before_pass_does_not_lose_concurrent_write(tmp_path):
    """A write that lands during a pass is not covered by that pass's clean record."""
    store = open_persistence(profile_scope(home=tmp_path))
    other = open_persistence(profile_scope(home=tmp_path))
    try:
        binding = _bindings(store, 1)[0]
        prepared: list[str] = []

        def prepare(room: HostedRoomBinding) -> str:
            prepared.append(room.room_id)
            if len(prepared) == 1:  # a second process appends while this pass is running
                state.append_event(
                    other, placement="profile", room_id=room.room_id, event_id="user:1", kind="message.user",
                    actor={"kind": "user", "id": "desktop"}, payload={"text": "hello"},
                    authority_gateway_id=GATEWAY, authority_epoch=1)
            return "idle"

        runtime = _runtime(store, (binding,), clock=Clock(), prepare=prepare)
        runtime.start()
        try:
            _wait_for(lambda: len(prepared) == 2, what="the write to be planned in a later pass")
            _idle_cycles(runtime, 4)  # no clock advance, no wakeup
            assert len(prepared) == 2, "the room kept re-planning after the write was folded in"
        finally:
            runtime.stop()
    finally:
        other.close()
        store.close()
