"""The Cup store: deterministic event ids, replay without double counting, torn and corrupt lines,
the frozen cup and its archive, atomic window writes, gzipped paths, the fence, the disk guard and
the control channel."""
from __future__ import annotations

import errno
import gzip
import hashlib
import json
import os
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

import pm.filesystem
from plugins.kalshi_desk.cup.lock import RunnerLock, cup_dir
from plugins.kalshi_desk.cup.store import (
    FOLDER_CAP_BYTES,
    MIN_FREE_BYTES,
    CupExists,
    CupFileCorrupt,
    CupHalted,
    CupMissing,
    CupRulesChanged,
    CupStore,
    EventConflict,
    EventsCorrupt,
    rules_sha256,
)

GB = 1024 ** 3
MB = 1024 ** 2
T0 = 1_796_256_000_000  # 2026-12-03T00:00:00Z
WINDOW = "m15:20261203T0015Z"
RULES = [
    {"schema": 1, "id": "alpha", "owner": "GM", "family": "both", "control": False,
     "entry": {"at": {"left_frac": 0.8}, "side": "above", "when": [{"f": "gap_usd", "min": 10}]},
     "exits": [], "sizing": {"contracts": 10}, "bank": {"save_share": 0.5}},
    {"schema": 1, "id": "control-coin", "owner": "control", "family": "both", "control": True,
     "entry": {"at": {"open": True}, "side": "flip", "salt": "s1", "when": []},
     "exits": [], "sizing": {"contracts": 10}},
]


class _Clock:
    def __init__(self, now: int = T0) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


def _disk(free: int):
    return lambda path: SimpleNamespace(total=100 * GB, used=100 * GB - free, free=free)


@pytest.fixture
def folder(tmp_path):
    return cup_dir(tmp_path)


def _start(folder) -> dict:
    return CupStore(folder, 1, clock=_Clock(), disk_usage=_disk(10 * GB)).start(
        RULES, "0.07", 100, T0, "cup-1", "abc1234")


def _store(folder, epoch=1, *, free=10 * GB, clock=None, fd_write=os.write, fence=None, start=True):
    """A runner's store; with *start* the folder holds a running cup first (writes need one)."""
    if start and not (folder / "cup.json").exists():
        _start(folder)
    return CupStore(folder, epoch, clock=clock or _Clock(), fence=fence, disk_usage=_disk(free),
                    fd_write=fd_write)


def _open_event():
    return {"kind": "window_open", "window": WINDOW, "family": "m15", "opens_ms": T0, "closes_ms": T0 + 900_000,
            "n": 1, "legs": [{"ticker": "KXBTC15M-26DEC030015", "role": "m15", "line": "97000.00", "cap": None}]}


def _decision(tick_ts_ms: int, price: str = "0.6000"):
    return {"kind": "decision", "window": WINDOW, "strategy": "alpha", "ticker": "KXBTC15M-26DEC030015",
            "action": "buy", "side": "yes", "contracts": 10, "price": price, "why": "entry",
            "tick_ts_ms": tick_ts_ms, "state": {"last_result": None}}


def _skip(reason: str = "stale"):
    return {"kind": "skip", "window": WINDOW, "strategy": "alpha", "ticker": None, "reason": reason, "why": "entry"}


def _lines(folder):
    return (folder / "events.jsonl").read_bytes().splitlines(keepends=True)


# --- event ids and replay --------------------------------------------------------------------


def test_ids_are_deterministic_per_window_strategy_and_kind(folder):
    store = _store(folder, epoch=7)

    opened = store.append(_open_event())
    first = store.append(_decision(T0 + 180_000))
    second = store.append(_decision(T0 + 181_000))
    gap = store.append({"kind": "runner_gap", "from_ms": T0, "to_ms": T0 + 5_000, "ts_ms": T0 + 6_000})

    assert opened["id"] == "m15:20261203T0015Z|-|window_open|0"
    assert first["id"] == "m15:20261203T0015Z|alpha|decision|0"
    assert second["id"] == "m15:20261203T0015Z|alpha|decision|1"
    assert gap["id"] == "-|-|runner_gap|0"
    assert (opened["epoch"], opened["ts_ms"]) == (7, T0)
    assert gap["ts_ms"] == T0 + 6_000
    assert [event["id"] for event in store.events()] == [opened["id"], first["id"], second["id"], gap["id"]]
    assert store.events()[1] == first


def test_without_n_an_identical_event_is_written_again(folder):
    store = _store(folder)

    first = store.append(_skip())
    again = store.append(_skip())

    assert (first["id"], again["id"]) == ("m15:20261203T0015Z|alpha|skip|0", "m15:20261203T0015Z|alpha|skip|1")
    assert len(_lines(folder)) == 2
    assert [event["reason"] for event in CupStore(folder, None).events()] == ["stale", "stale"]


def test_an_append_naming_its_occurrence_is_stored_once_even_after_a_restart(folder):
    store = _store(folder, epoch=1)
    stored = store.append(_decision(T0 + 180_000), n=0)

    assert store.append(_decision(T0 + 180_000), n=0) == stored
    assert store.append(stored) == stored
    restarted = _store(folder, epoch=2, clock=_Clock(T0 + 60_000))
    assert restarted.append(_decision(T0 + 180_000), n=0) == stored
    assert len(_lines(folder)) == 1

    later = restarted.append(_decision(T0 + 240_000))
    assert later["id"] == "m15:20261203T0015Z|alpha|decision|1"
    assert later["epoch"] == 2
    assert restarted.append(_decision(T0 + 240_000), n=1) == later
    assert len(_lines(folder)) == 2


def test_an_occurrence_stored_with_other_fields_is_a_conflict(folder):
    store = _store(folder)
    stored = store.append(_decision(T0 + 180_000), n=0)

    with pytest.raises(EventConflict, match=r"event m15:20261203T0015Z\|alpha\|decision\|0 is already stored"):
        store.append(_decision(T0 + 999_000), n=0)
    with pytest.raises(EventConflict, match="already stored with other fields"):
        store.append({**_decision(T0 + 999_000), "id": stored["id"]})
    with pytest.raises(EventConflict, match="does not fit its fields"):
        store.append({**_decision(T0 + 200_000), "id": "m15:20261203T0015Z|beta|decision|1"})
    with pytest.raises(EventConflict, match="does not fit its fields and n=3"):
        store.append({**_decision(T0 + 200_000), "id": "m15:20261203T0015Z|alpha|decision|1"}, n=3)
    for bad in (-1, True, "0"):
        with pytest.raises(ValueError, match="occurrence number from 0"):
            store.append(_decision(T0 + 200_000), n=bad)
    assert len(_lines(folder)) == 1


def test_events_must_be_plain_json_with_a_known_kind_and_window(folder):
    store = _store(folder)
    from decimal import Decimal

    with pytest.raises(ValueError, match="unknown event kind"):
        store.append({"kind": "trade", "window": WINDOW})
    with pytest.raises(ValueError, match="needs a window"):
        store.append({"kind": "fill", "strategy": "alpha"})
    with pytest.raises(ValueError, match="without '|'"):
        store.append({"kind": "skip", "window": WINDOW, "strategy": "a|b", "reason": "stale"})
    with pytest.raises(ValueError, match="plain JSON"):
        store.append({**_decision(T0), "price": Decimal("0.6")})
    assert not (folder / "events.jsonl").exists()


def test_a_reader_store_reads_but_never_writes(folder):
    writer = _store(folder)
    stored = writer.append(_open_event())
    reader = CupStore(folder, None)

    assert reader.events() == [stored]
    for write in (lambda: reader.append(_decision(T0)), lambda: reader.write_window(WINDOW, {}),
                  reader.archive):
        with pytest.raises(RuntimeError, match="no epoch"):
            write()


# --- torn and corrupt lines ------------------------------------------------------------------


def test_a_torn_last_line_is_ignored_and_cut_off_by_the_next_append(folder):
    store = _store(folder)
    opened = store.append(_open_event())
    decided = store.append(_decision(T0 + 180_000))
    with open(folder / "events.jsonl", "ab") as handle:
        handle.write(b'{"id":"m15:20261203T0015Z|alpha|fill|0","kind":"fi')

    assert CupStore(folder, None).events() == [opened, decided]

    restarted = _store(folder, epoch=2)
    skipped = restarted.append(_skip())
    assert restarted.events() == [opened, decided, skipped]
    raw = (folder / "events.jsonl").read_bytes()
    assert raw.endswith(b"\n")
    assert b'"kind":"fi' not in raw
    assert len(raw.splitlines()) == 3


def test_a_corrupt_middle_line_raises_a_named_error(folder):
    store = _store(folder)
    store.append(_open_event())
    with open(folder / "events.jsonl", "ab") as handle:
        handle.write(b"{garbage}\n")
        handle.write(json.dumps({"id": "x|-|window_close|0", "kind": "window_close", "window": "x"}).encode() + b"\n")

    with pytest.raises(EventsCorrupt, match="events.jsonl line 2 is corrupt"):
        CupStore(folder, None).events()
    with pytest.raises(EventsCorrupt):
        _store(folder, epoch=2).append(_decision(T0 + 180_000))


def test_a_stored_id_that_does_not_fit_its_fields_is_corrupt(folder):
    store = _store(folder)
    store.append(_open_event())
    with open(folder / "events.jsonl", "ab") as handle:
        handle.write(json.dumps({"id": "y|-|window_close|0", "kind": "window_close", "window": "x"}).encode() + b"\n")

    with pytest.raises(EventsCorrupt, match=r"line 2 has id 'y\|-\|window_close\|0', which does not fit"):
        _store(folder, epoch=2).append(_decision(T0 + 180_000))


# --- the frozen cup and its archive ----------------------------------------------------------


def test_start_freezes_the_cup_once(tmp_path, folder):
    store = _store(folder, clock=_Clock(T0 + 61_000), start=False)

    cup = store.start(RULES, "0.07", 100, T0 + 120_000, "cup-1", "abc1234")

    canonical = json.dumps(RULES, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sha = hashlib.sha256(canonical).hexdigest()
    assert cup == {
        "schema": 1, "id": f"20261203T000101Z-{sha[:8]}", "frozen_ms": T0 + 61_000, "rules": RULES,
        "rules_sha256": sha, "fee_rate": "0.07", "target": 100, "starts_ms": T0 + 120_000,
        "engine_version": "cup-1", "git_sha": "abc1234", "root": str(tmp_path),
    }
    assert rules_sha256(RULES) == sha
    assert store.load_cup() == cup
    assert json.loads((folder / "cup.json").read_bytes()) == cup

    with pytest.raises(CupExists, match="archive it before starting a new one"):
        store.start(RULES, "0.07", 100, T0 + 120_000, "cup-1", "abc1234")


def test_nothing_is_written_without_a_cup_and_start_refuses_a_stray_log(folder):
    store = _store(folder, start=False)
    with pytest.raises(TypeError, match="never a float"):
        store.start(RULES, 0.07, 100, T0, "cup-1", "abc1234")
    for write in (lambda: store.append(_open_event()), lambda: store.write_window(WINDOW, {}),
                  lambda: store.append_path(WINDOW, {}), lambda: store.close_path(WINDOW)):
        with pytest.raises(CupMissing, match="no cup is running here"):
            write()
    assert not folder.exists() or sorted(path.name for path in folder.iterdir()) == []

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "events.jsonl").write_bytes(b"")
    with pytest.raises(CupExists, match="without a cup.json"):
        store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    assert store.load_cup() is None


def test_verify_catches_a_changed_rule_and_a_hand_edited_cup(folder):
    store = _store(folder, start=False)
    with pytest.raises(CupMissing):
        store.verify(RULES)
    store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")

    assert store.verify(json.loads(json.dumps(RULES)))["rules_sha256"] == rules_sha256(RULES)
    changed = json.loads(json.dumps(RULES))
    changed[0]["sizing"]["contracts"] = 11
    with pytest.raises(CupRulesChanged, match="the rules changed since Start"):
        store.verify(changed)

    edited = json.loads((folder / "cup.json").read_bytes())
    edited["rules"] = changed
    (folder / "cup.json").write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(CupRulesChanged, match="cup.json was edited"):
        store.verify(changed)


def _fill_cup(store):
    store.append(_open_event())
    store.write_window(WINDOW, {"window": WINDOW})
    store.append_path(WINDOW, {"ts_ms": T0, "yes_bid": "0.50"})


def test_archive_moves_the_cup_away_so_a_new_one_can_start(folder):
    store = _store(folder, start=False)
    cup = store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    _fill_cup(store)
    store.write_control("start")

    target = store.archive()

    assert target == folder / "archive" / cup["id"]
    assert sorted(path.name for path in target.iterdir()) == ["cup.json", "events.jsonl", "paths", "windows"]
    assert sorted(path.name for path in (folder / "archive").iterdir()) == [cup["id"]]
    assert store.load_cup() is None
    assert store.events() == []
    with pytest.raises(CupMissing):
        store.append(_open_event())
    with pytest.raises(CupMissing, match="no cup to archive"):
        store.archive()
    # The control log stays, so its seqs keep rising across cups and a runner never re-applies one.
    assert [record["seq"] for record in store.read_controls()] == [1]

    fresh = store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    assert fresh["id"] == cup["id"]
    with pytest.raises(FileExistsError, match="never overwritten"):
        store.archive()
    assert store.load_cup() == fresh


def _fail_moving(monkeypatch, name):
    real = os.replace

    def replace(src, dst):
        if Path(src).name == name:
            raise OSError(errno.EIO, "I/O error")
        real(src, dst)

    monkeypatch.setattr(os, "replace", replace)


def test_an_interrupted_archive_leaves_no_live_cup_and_finishes_on_the_next_run(folder, monkeypatch):
    store = _store(folder, start=False)
    cup = store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    _fill_cup(store)
    events = store.events()

    with monkeypatch.context() as patch:
        _fail_moving(patch, "windows")
        with pytest.raises(OSError, match="I/O error"):
            store.archive()

    staging = folder / "archive" / f"{cup['id']}.moving"
    assert sorted(path.name for path in staging.iterdir()) == ["cup.json", "events.jsonl"]
    assert store.load_cup() is None
    for write in (lambda: store.append(_decision(T0 + 180_000)), lambda: store.write_window(WINDOW, {})):
        with pytest.raises(CupMissing):
            write()
    with pytest.raises(CupExists, match=f"archiving {cup['id']} is unfinished"):
        store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")

    target = store.archive()

    assert target == folder / "archive" / cup["id"]
    assert sorted(path.name for path in (folder / "archive").iterdir()) == [cup["id"]]
    assert sorted(path.name for path in target.iterdir()) == ["cup.json", "events.jsonl", "paths", "windows"]
    assert CupStore(target, None).events() == events
    assert json.loads((target / "cup.json").read_bytes()) == cup
    assert store.start(RULES, "0.07", 100, T0 + 1, "cup-1", "abc1234")["id"] == cup["id"]


def test_an_archive_cut_before_its_first_move_keeps_the_cup_live_and_reruns(folder, monkeypatch):
    store = _store(folder, start=False)
    cup = store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    _fill_cup(store)

    with monkeypatch.context() as patch:
        _fail_moving(patch, "cup.json")
        with pytest.raises(OSError, match="I/O error"):
            store.archive()

    assert store.load_cup() == cup
    assert store.append(_skip())["id"] == "m15:20261203T0015Z|alpha|skip|0"

    target = store.archive()
    assert sorted(path.name for path in (folder / "archive").iterdir()) == [cup["id"]]
    assert len(CupStore(target, None).events()) == 2


# --- windows and paths -----------------------------------------------------------------------


def test_window_summaries_are_replaced_atomically(folder, monkeypatch):
    store = _store(folder)
    path = store.write_window(WINDOW, {"window": WINDOW, "marks": [1]})
    assert path == folder / "windows" / "m15_20261203T0015Z.json"
    store.write_window(WINDOW, {"window": WINDOW, "marks": [1, 2]})
    assert json.loads(path.read_bytes()) == {"window": WINDOW, "marks": [1, 2]}

    def refuse(temporary, target):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(pm.filesystem, "replace_when_free", refuse)
        with pytest.raises(CupHalted, match="halted: disk full while writing windows/m15_20261203T0015Z.json"):
            store.write_window(WINDOW, {"window": WINDOW, "marks": [1, 2, 3]})
    assert json.loads(path.read_bytes()) == {"window": WINDOW, "marks": [1, 2]}
    assert sorted(p.name for p in path.parent.iterdir()) == ["m15_20261203T0015Z.json"]
    assert store.halted_reason.startswith("halted: disk full")

    with pytest.raises(ValueError, match="cannot name a file"):
        _store(folder).write_window("../escape", {})


def test_a_finished_path_is_gzipped_and_the_plain_file_removed(folder):
    store = _store(folder)
    rows = [{"ts_ms": T0 + i * 1000, "yes_bid": "0.50", "yes_ask": "0.52", "spot": "97000.10"} for i in range(3)]
    for row in rows:
        store.append_path(WINDOW, row)
    plain = folder / "paths" / "m15_20261203T0015Z.jsonl"
    assert len(plain.read_bytes().splitlines()) == 3

    packed = store.close_path(WINDOW)

    assert packed == folder / "paths" / "m15_20261203T0015Z.jsonl.gz"
    assert not plain.exists()
    assert [json.loads(line) for line in gzip.decompress(packed.read_bytes()).splitlines()] == rows
    assert store.close_path(WINDOW) == packed
    with pytest.raises(ValueError, match="already closed"):
        store.append_path(WINDOW, rows[0])
    assert store.close_path("m15:20261203T0030Z") is None


def test_a_torn_path_line_is_cut_before_the_next_row_and_before_gzip(folder):
    rows = [{"ts_ms": T0 + i * 1000, "spot": "97000.10"} for i in range(4)]
    _store(folder).append_path(WINDOW, rows[0])
    plain = folder / "paths" / "m15_20261203T0015Z.jsonl"
    with open(plain, "ab") as handle:
        handle.write(b'{"ts_ms":17962560')

    restarted = _store(folder, epoch=2)
    restarted.append_path(WINDOW, rows[1])
    restarted.append_path(WINDOW, rows[2])
    assert [json.loads(line) for line in plain.read_bytes().splitlines()] == rows[:3]

    with open(plain, "ab") as handle:
        handle.write(b'{"ts_ms":1796')
    packed = restarted.close_path(WINDOW)
    assert [json.loads(line) for line in gzip.decompress(packed.read_bytes()).splitlines()] == rows[:3]


# --- the fence -------------------------------------------------------------------------------


def test_a_fence_that_says_stop_blocks_every_write_and_writes_nothing(folder):
    stop = [False]
    store = _store(folder, fence=lambda: stop[0])
    store.append(_open_event())
    before = (folder / "events.jsonl").read_bytes()

    stop[0] = True
    writes = (lambda: store.append(_decision(T0 + 180_000)), lambda: store.write_window(WINDOW, {}),
              lambda: store.append_path(WINDOW, {}), lambda: store.close_path(WINDOW), store.archive,
              lambda: store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234"))
    for write in writes:
        with pytest.raises(CupHalted) as halted:
            write()
        assert halted.value.reason == "fenced"
    assert (folder / "events.jsonl").read_bytes() == before
    assert not (folder / "windows").exists() and not (folder / "paths").exists()
    assert store.load_cup() is not None

    stop[0] = False
    assert store.halted_reason is None
    assert store.append(_decision(T0 + 180_000))["id"] == "m15:20261203T0015Z|alpha|decision|0"


def test_a_runner_that_lost_its_lock_is_fenced_out_of_the_log(folder):
    clock = _Clock()
    lock = RunnerLock(folder, clock=clock)
    assert lock.try_acquire()
    lock.write_owner(1, 100, folder.parent)
    store = _store(folder, clock=clock, fence=lambda: lock.fenced(1))
    store.append(_open_event())

    lock.release()

    with pytest.raises(CupHalted, match="fenced"):
        store.append(_decision(T0 + 180_000))
    assert len(_lines(folder)) == 1


# --- disk guard ------------------------------------------------------------------------------


def test_under_500_mb_free_halts_and_appends_nothing(folder):
    store = _store(folder, free=MIN_FREE_BYTES - 1)

    assert store.disk_ok() == (False, "halted: disk has 499 MB free, under the 500 MB floor")
    with pytest.raises(CupHalted) as halted:
        store.append(_open_event())
    assert halted.value.reason == "halted: disk has 499 MB free, under the 500 MB floor"
    assert store.halted_reason == halted.value.reason
    assert not (folder / "events.jsonl").exists()
    for write in (lambda: store.write_window(WINDOW, {}), lambda: store.append_path(WINDOW, {}),
                  lambda: store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")):
        with pytest.raises(CupHalted):
            write()
    assert sorted(path.name for path in folder.iterdir()) == ["cup.json"]

    assert _store(folder, free=MIN_FREE_BYTES).disk_ok() == (True, "disk has 500 MB free")


def test_a_disk_full_write_halts_with_the_reason_remembered(folder):
    good = _store(folder)
    kept = good.append(_open_event())
    before = (folder / "events.jsonl").read_bytes()

    def disk_full(fd, data):
        raise OSError(28, "No space left on device")

    store = _store(folder, epoch=2, fd_write=disk_full)
    with pytest.raises(CupHalted) as halted:
        store.append(_decision(T0 + 180_000))
    assert halted.value.reason == ("halted: disk full while writing events.jsonl "
                                   "([Errno 28] No space left on device)")
    assert store.halted_reason == halted.value.reason
    assert (folder / "events.jsonl").read_bytes() == before

    with pytest.raises(CupHalted, match="disk full"):
        store.append(_decision(T0 + 181_000))
    assert CupStore(folder, None).events() == [kept]


def test_a_short_write_is_cut_back_before_the_store_halts(folder):
    _store(folder).append(_open_event())
    before = (folder / "events.jsonl").read_bytes()

    def half(fd, data):
        return os.write(fd, data[: len(data) // 2])

    store = _store(folder, epoch=2, fd_write=half)
    with pytest.raises(CupHalted, match=r"halted: disk took only \d+ of \d+ bytes for events.jsonl"):
        store.append(_decision(T0 + 180_000))
    assert (folder / "events.jsonl").read_bytes() == before


def test_the_folder_cap_counts_replay_but_not_archived_cups(folder):
    store = _store(folder)
    assert FOLDER_CAP_BYTES == 100 * MB
    store.append(_open_event())
    (folder / "replay").mkdir()
    (folder / "replay" / "run.json").write_bytes(b"x" * 1000)
    (folder / "archive" / "old").mkdir(parents=True)
    (folder / "archive" / "old" / "events.jsonl").write_bytes(b"y" * 5000)

    size = store.folder_bytes()
    assert size == (folder / "events.jsonl").stat().st_size + (folder / "cup.json").stat().st_size + 1000
    assert store.over_cap() is False
    assert store.over_cap(cap_bytes=size) is False
    assert store.over_cap(cap_bytes=size - 1) is True


# --- control channel -------------------------------------------------------------------------


def test_control_commands_append_with_rising_seqs(folder):
    route = CupStore(folder, None, clock=_Clock(T0 + 5))
    assert route.read_controls() == []

    assert route.write_control("start") == {"seq": 1, "command": "start", "ts_ms": T0 + 5}
    route.write_control("pause")
    route.write_control("pause")
    assert [(r["seq"], r["command"]) for r in route.read_controls()] == [(1, "start"), (2, "pause"), (3, "pause")]
    assert route.read_controls(after=2) == [{"seq": 3, "command": "pause", "ts_ms": T0 + 5}]
    assert route.read_controls(after=3) == []

    with pytest.raises(ValueError, match="not one of start, pause, resume"):
        route.write_control("stop")
    halted = _store(folder, free=MIN_FREE_BYTES - 1)
    with pytest.raises(CupHalted):
        halted.append(_open_event())
    assert halted.write_control("resume")["seq"] == 4


def test_routes_posting_at_once_get_every_seq_exactly_once(folder):
    posted: list[int] = []
    failures: list[BaseException] = []

    def post(command):
        route = CupStore(folder, None)
        try:
            for _ in range(5):
                posted.append(route.write_control(command)["seq"])
        except Exception as exc:  # a thread cannot raise into the test; the assert below reports it
            failures.append(exc)

    threads = [threading.Thread(target=post, args=(("pause", "resume")[i % 2],)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert failures == []
    assert sorted(posted) == list(range(1, 41))
    assert [record["seq"] for record in CupStore(folder, None).read_controls()] == list(range(1, 41))


def test_a_torn_control_line_is_cut_and_a_corrupt_one_is_named(folder):
    route = CupStore(folder, None, clock=_Clock(T0))
    route.write_control("start")
    with open(folder / "control.jsonl", "ab") as handle:
        handle.write(b'{"seq":2,"comm')

    assert [record["seq"] for record in route.read_controls()] == [1]
    assert route.write_control("pause")["seq"] == 2
    assert len((folder / "control.jsonl").read_bytes().splitlines()) == 2

    with open(folder / "control.jsonl", "ab") as handle:
        handle.write(b'{"seq":9,"command":"pause","ts_ms":1}\n')
    with pytest.raises(CupFileCorrupt, match="line 3 is not control command 3"):
        route.read_controls()


def test_start_keeps_the_runners_extra_fields_and_an_unread_git_sha(folder):
    store = _store(folder, start=False)
    with pytest.raises(ValueError, match="extra fields rules_sha256 would replace"):
        store.start(RULES, "0.07", 100, T0, "cup-1", None, extra={"rules_sha256": "x"})
    cup = store.start(RULES, "0.07", 100, T0, "cup-1", None,
                      extra={"primary": "alpha", "primary_group": ["alpha"], "control_seq": 3})
    assert (cup["git_sha"], cup["primary"], cup["primary_group"], cup["control_seq"]) == (None, "alpha", ["alpha"], 3)
    assert store.load_cup() == cup
