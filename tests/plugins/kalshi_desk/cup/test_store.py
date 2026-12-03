"""The Cup store: deterministic event ids, torn and corrupt lines, the frozen cup, atomic window
writes, gzipped paths, the disk guard and the control channel."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from types import SimpleNamespace

import pytest

import pm.filesystem
from plugins.kalshi_desk.cup.lock import cup_dir
from plugins.kalshi_desk.cup.store import (
    FOLDER_CAP_BYTES,
    MIN_FREE_BYTES,
    CupExists,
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


def _store(folder, epoch=1, *, free=10 * GB, clock=None, fd_write=os.write):
    return CupStore(folder, epoch, clock=clock or _Clock(), disk_usage=_disk(free), fd_write=fd_write)


def _open_event():
    return {"kind": "window_open", "window": WINDOW, "family": "m15", "opens_ms": T0, "closes_ms": T0 + 900_000,
            "n": 1, "legs": [{"ticker": "KXBTC15M-26DEC030015", "role": "m15", "line": "97000.00", "cap": None}]}


def _decision(tick_ts_ms: int, price: str = "0.6000"):
    return {"kind": "decision", "window": WINDOW, "strategy": "alpha", "ticker": "KXBTC15M-26DEC030015",
            "action": "buy", "side": "yes", "contracts": 10, "price": price, "why": "entry",
            "tick_ts_ms": tick_ts_ms, "state": {"last_result": None}}


def _lines(folder):
    return (folder / "events.jsonl").read_bytes().splitlines(keepends=True)


# --- event ids and dedupe --------------------------------------------------------------------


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


def test_the_same_event_appended_twice_is_stored_once_even_after_a_restart(folder):
    store = _store(folder, epoch=1)
    stored = store.append(_decision(T0 + 180_000))

    assert store.append(_decision(T0 + 180_000)) == stored
    assert store.append(stored) == stored
    restarted = _store(folder, epoch=2, clock=_Clock(T0 + 60_000))
    assert restarted.append(_decision(T0 + 180_000)) == stored
    assert len(_lines(folder)) == 1

    later = restarted.append(_decision(T0 + 240_000))
    assert later["id"] == "m15:20261203T0015Z|alpha|decision|1"
    assert later["epoch"] == 2
    assert len(_lines(folder)) == 2


def test_an_event_claiming_a_taken_or_wrong_id_is_refused(folder):
    store = _store(folder)
    stored = store.append(_decision(T0 + 180_000))

    with pytest.raises(EventConflict, match="already stored with other fields"):
        store.append({**_decision(T0 + 999_000), "id": stored["id"]})
    with pytest.raises(EventConflict, match="next decision here is"):
        store.append({**_decision(T0 + 200_000), "id": "m15:20261203T0015Z|alpha|decision|5"})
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


def test_a_reader_store_reads_but_never_appends(folder):
    writer = _store(folder)
    stored = writer.append(_open_event())
    reader = CupStore(folder, None)

    assert reader.events() == [stored]
    with pytest.raises(RuntimeError, match="no epoch"):
        reader.append(_decision(T0))


# --- torn and corrupt lines ------------------------------------------------------------------


def test_a_torn_last_line_is_ignored_and_cut_off_by_the_next_append(folder):
    store = _store(folder)
    opened = store.append(_open_event())
    decided = store.append(_decision(T0 + 180_000))
    with open(folder / "events.jsonl", "ab") as handle:
        handle.write(b'{"id":"m15:20261203T0015Z|alpha|fill|0","kind":"fi')

    assert CupStore(folder, None).events() == [opened, decided]

    restarted = _store(folder, epoch=2)
    filled = restarted.append({"kind": "skip", "window": WINDOW, "strategy": "alpha", "ticker": None,
                               "reason": "stale", "why": "entry"})
    assert restarted.events() == [opened, decided, filled]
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


# --- the frozen cup --------------------------------------------------------------------------


def test_start_freezes_the_cup_once(tmp_path, folder):
    store = _store(folder, clock=_Clock(T0 + 61_000))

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


def test_start_refuses_a_float_fee_and_a_stray_event_log(folder):
    store = _store(folder)
    with pytest.raises(TypeError, match="never a float"):
        store.start(RULES, 0.07, 100, T0, "cup-1", "abc1234")
    store.append(_open_event())
    with pytest.raises(CupExists, match="without a cup.json"):
        store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    assert store.load_cup() is None


def test_verify_catches_a_changed_rule_and_a_hand_edited_cup(folder):
    store = _store(folder)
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


def test_archive_moves_the_cup_away_so_a_new_one_can_start(folder):
    store = _store(folder)
    cup = store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    store.append(_open_event())
    store.write_window(WINDOW, {"window": WINDOW})
    store.append_path(WINDOW, {"ts_ms": T0, "yes_bid": "0.50"})
    store.write_control("start", 1)

    target = store.archive()

    assert target == folder / "archive" / cup["id"]
    assert sorted(path.name for path in target.iterdir()) == ["cup.json", "events.jsonl", "paths", "windows"]
    assert store.load_cup() is None
    assert store.events() == []
    assert store.read_control()["seq"] == 1
    fresh = store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    assert fresh["id"] == cup["id"]
    with pytest.raises(FileExistsError, match="never overwritten"):
        store.archive()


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
    assert not (folder / "windows").exists() and not (folder / "cup.json").exists()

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
    assert size == (folder / "events.jsonl").stat().st_size + 1000
    assert store.over_cap() is False
    assert store.over_cap(cap_bytes=size) is False
    assert store.over_cap(cap_bytes=size - 1) is True


# --- control channel -------------------------------------------------------------------------


def test_control_commands_need_a_rising_sequence(folder):
    route = CupStore(folder, None, clock=_Clock(T0 + 5))
    assert route.read_control() is None

    assert route.write_control("start", 1) == {"command": "start", "seq": 1, "ts_ms": T0 + 5}
    route.write_control("pause", 2)
    assert route.read_control() == {"command": "pause", "seq": 2, "ts_ms": T0 + 5}

    with pytest.raises(ValueError, match="not after the current 2"):
        route.write_control("resume", 2)
    with pytest.raises(ValueError, match="not one of start, pause, resume"):
        route.write_control("stop", 3)
    assert route.read_control()["command"] == "pause"
