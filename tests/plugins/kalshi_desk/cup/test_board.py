"""``standings.json``: the counts from the log, the words each row gets, one worker run at a time with the newest
request winning, an atomic write a reader never sees half of, and the measured time of one run over 100 windows
and every default rule. Every test works in its own tmp_path; worker threads run only when the test runs them."""
from __future__ import annotations

import contextlib
import json
import logging
import sys
import threading
import time
from pathlib import Path

import pytest

import pm.filesystem
from plugins.kalshi_desk.cup import board, rules as rules_mod, standings
from plugins.kalshi_desk.cup.lock import cup_dir
from plugins.kalshi_desk.cup.store import CupStore
from plugins.kalshi_desk.cup.windows import window_id

T0 = 1_796_256_000_000  # 2026-12-03T00:00:00Z
SECOND, MINUTE, QUARTER, HOUR = 1000, 60_000, 900_000, 3_600_000
GB = 1024 ** 3
DEFAULTS = rules_mod.load_default()
PRIMARY_GROUP = ["gm-blackjack-a-early", "gm-blackjack-a-wait", "gm-blackjack-b-early", "gm-blackjack-b-wait"]


def _disk(path):
    return type("Usage", (), {"free": 10 * GB, "total": 100 * GB, "used": 90 * GB})()


class Held:
    def __init__(self):
        self.queued = []

    def __call__(self, target, name):
        held = self

        class Thread:
            def start(self):
                held.queued.append((name, target))

        return Thread()

    def run_all(self):
        while self.queued:
            self.queued.pop(0)[1]()


def _cup(folder, rules=DEFAULTS):
    store = CupStore(folder, 1, clock=lambda: T0 - MINUTE, disk_usage=_disk)
    store.start(rules, "0.07", 100, T0 - MINUTE, "cup-engine-1", "abc1234",
                extra={"primary": "gm-blackjack-a-early", "primary_group": PRIMARY_GROUP, "control_seq": 0})
    return store


def _hundred_windows(folder):
    """100 windows (75 quarter hours, 25 hours), every default rule buying 10 at 0.50 in each and every leg
    settled; written as the runner's lines, straight to the file."""
    _cup(folder)
    lines = []

    def add(event, n=0):
        key = f"{event['window']}|{event.get('strategy') or '-'}|{event['kind']}|{n}"
        lines.append(json.dumps({"id": key, **event, "epoch": 1}, separators=(",", ":")))

    for k in range(100):
        family = "m15" if k < 75 else "hourly"
        length = QUARTER if family == "m15" else HOUR
        opens = T0 + k * HOUR
        closes = opens + length
        wid = window_id(family, closes)
        ticker = f"K{k}"
        legs = [{"ticker": ticker, "role": "m15" if family == "m15" else "strike", "line": "60000", "cap": None}]
        add({"kind": "window_open", "window": wid, "family": family, "opens_ms": opens, "closes_ms": closes,
             "n": k + 1, "legs": legs, "ts_ms": opens})
        for rule in DEFAULTS:
            side = "yes" if (k + len(rule["id"])) % 3 else "no"
            add({"kind": "decision", "window": wid, "strategy": rule["id"], "ticker": ticker, "action": "buy",
                 "side": side, "contracts": 10, "price": "0.5000", "why": "entry", "tick_ts_ms": opens,
                 "ts_ms": opens, "state": {}, "unscored_own_windows": 0})
            add({"kind": "fill", "window": wid, "strategy": rule["id"], "ticker": ticker, "action": "buy",
                 "side": side, "contracts": 10, "price": "0.5000", "fee_cc": 1750, "why": "entry",
                 "decision": f"{wid}|{rule['id']}|decision|0", "tick_ts_ms": opens + SECOND,
                 "ts_ms": opens + SECOND})
        add({"kind": "window_close", "window": wid, "ts_ms": closes})
        add({"kind": "settle", "window": wid, "ticker": ticker, "result": "yes" if k % 2 else "no",
             "expiration_value": "60000", "settled_ms": closes + MINUTE, "ts_ms": closes + MINUTE})
    (folder / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_one_standings_run_over_100_windows_and_every_default_rule_is_timed_and_recorded(tmp_path):
    folder = cup_dir(tmp_path)
    folder.mkdir(parents=True)
    _hundred_windows(folder)
    worker = board.Board(folder, thread_factory=Held(), clock=lambda: T0 + 200 * HOUR)

    began = time.perf_counter()
    body = worker.write_once(seq=1)
    spent = time.perf_counter() - began
    print(f"one standings run over 100 windows x {len(DEFAULTS)} rules: {spent:.2f} s "
          f"(standings_ms {body['standings_ms']})")

    assert json.loads((folder / board.STANDINGS_FILE).read_bytes()) == body
    assert (body["scored"], body["closed"], body["in_flight"], body["valid_windows"]) == (100, 100, 0, 100)
    assert body["standings_ms"] > 0 and abs(body["standings_ms"] - spent * 1000) < 1000
    assert {len(rows) for rows in body["tables"].values()} == {len(DEFAULTS)}
    assert body["verdict"] == body["verdicts"]["combined"] and body["verdict"]["state"] in ("leader", "no_winner")


def _open(window, family, opens, closes, n, ticker="K"):
    return {"id": f"{window}|-|window_open|0", "kind": "window_open", "window": window, "family": family,
            "opens_ms": opens, "closes_ms": closes, "n": n, "ts_ms": opens,
            "legs": [{"ticker": ticker, "role": "m15", "line": "60000", "cap": None}]}


def test_the_tally_counts_scored_closed_and_in_flight_the_way_the_runner_does():
    first, second, third = (window_id("m15", T0 + k * QUARTER) for k in (1, 2, 3))
    late = window_id("hourly", T0 + HOUR)
    events = [
        _open(first, "m15", T0, T0 + QUARTER, 1),
        _open(late, "hourly", T0, T0 + HOUR, None),
        {"kind": "void", "window": late, "strategy": None, "reason": "no spot at open"},
        {"kind": "window_close", "window": late},
        {"kind": "window_close", "window": first},
        {"kind": "settle", "window": first, "ticker": "K", "result": "yes"},
        _open(second, "m15", T0 + QUARTER, T0 + 2 * QUARTER, 2),
        {"kind": "void", "window": second, "strategy": None, "reason": "feed outage"},
        {"kind": "window_close", "window": second},
        _open(third, "m15", T0 + 2 * QUARTER, T0 + 3 * QUARTER, 3),
        {"kind": "void", "window": third, "strategy": "x", "reason": "own"},
    ]
    counts = board.tally(events)

    assert (counts["scored"], counts["closed"], counts["in_flight"]) == (1, 2, 1)
    assert [(item["id"], item["n"], item["closed"], item["scored"], item["void"]) for item in counts["windows"]] == [
        (first, 1, True, True, None), (second, 2, True, False, "feed outage"), (third, 3, False, False, None),
        (late, None, True, False, "no spot at open")]


def _row(rule_id, *, control=False, trades=10, windows=10, mean=0.0, net=0):
    return {"id": rule_id, "control": control, "trades": trades, "windows": windows, "net_per_contract_cc": mean,
            "net_cc": net}


def test_every_row_gets_its_standing_in_words_against_the_best_luck_control():
    rows = [
        _row("leader", trades=40, mean=900.0, net=50_000),
        _row("young", trades=12, mean=400.0, net=8000),
        _row("unproven", trades=35, mean=300.0, net=6000),
        _row("loser", mean=-500.0, net=-9000),
        _row("level", mean=100.0, net=100),
        _row("idle", trades=0, mean=0.0),
        _row("luck-a", control=True, mean=150.0, net=2000),
        _row("luck-b", control=True, mean=-50.0, net=-400),
    ]
    marked = {row["id"]: row for row in board.mark_standing(rows, {"state": "leader", "leader": "leader"})}

    assert {key: (row["standing"], row["standing_text"], row["best_luck"]) for key, row in marked.items()} == {
        "leader": ("leading", "leading", False),
        "young": ("ahead", "ahead but not proven yet (needs 30 traded windows)", False),
        "unproven": ("ahead", "ahead but not proven yet (the luck test has not cleared it)", False),
        "loser": ("behind", "behind", False),
        "level": ("no_better_than_luck", "no better than luck so far", False),
        "idle": ("did_not_trade", "did not trade yet", False),
        "luck-a": ("luck", "best luck control", True),
        "luck-b": ("luck", "luck control", False),
    }
    unled = {row["id"]: row["standing"] for row in board.mark_standing(rows, {"state": "no_winner", "leader": None})}
    assert unled["leader"] == "ahead", "only the table's own verdict names a leader"
    assert rows[0].get("standing") is None, "the rows handed in are not changed"


def test_requests_while_a_run_works_fold_into_one_more_run_over_the_newest_log(tmp_path):
    folder = cup_dir(tmp_path)
    folder.mkdir(parents=True)
    store = _cup(folder)
    seen = []

    def compute(events, cup):
        seen.append(len(events))
        if len(seen) == 1:
            for k in range(3):
                store.append(_open(window_id("m15", T0 + (k + 1) * QUARTER), "m15", T0 + k * QUARTER,
                                   T0 + (k + 1) * QUARTER, k + 1))
                worker.request()
        return standings.standings(events, cup["rules"], says=rules_mod.says, target=cup["target"])

    threads = Held()
    worker = board.Board(folder, thread_factory=threads, clock=lambda: T0, compute=compute)
    worker.request()
    assert len(threads.queued) == 1 and worker.view()["busy"] is True
    threads.run_all()

    assert seen == [0, 3], "three requests during the first run made one more run, over all three new lines"
    assert board.read(folder)["seq"] == 4 and board.read(folder)["windows"][-1]["n"] == 3
    assert worker.view() == {"ts_ms": T0, "as_of_window": 0, "ms": board.read(folder)["standings_ms"],
                             "busy": False, "error": None}
    worker.request()
    assert len(threads.queued) == 1, "an idle worker starts a new thread for the next request"


def test_a_reader_sees_the_old_file_or_the_new_one_never_half_and_a_cut_write_keeps_the_old(tmp_path, monkeypatch):
    folder = cup_dir(tmp_path)
    folder.mkdir(parents=True)
    store = _cup(folder)
    worker = board.Board(folder, thread_factory=Held(), clock=lambda: T0)
    old = worker.write_once(seq=1)
    store.append(_open(window_id("m15", T0 + QUARTER), "m15", T0, T0 + QUARTER, 1))
    real_replace = pm.filesystem.replace_when_free
    seen = []

    def watched(temporary, path):
        seen.append((json.loads((folder / board.STANDINGS_FILE).read_bytes())["seq"],
                     json.loads(Path(temporary).read_bytes())["seq"]))
        return real_replace(temporary, path)

    monkeypatch.setattr(pm.filesystem, "replace_when_free", watched)
    worker.write_once(seq=2)
    assert seen == [(1, 2)], "until the one replace, the file is the whole old one; the new one is whole beside it"
    assert board.read(folder)["seq"] == 2

    def cut(temporary, path):
        raise OSError("power cut before the replace")

    monkeypatch.setattr(pm.filesystem, "replace_when_free", cut)
    with pytest.raises(OSError, match="power cut"):
        worker.write_once(seq=3)
    assert board.read(folder)["seq"] == 2
    assert [path.name for path in folder.iterdir() if path.name.startswith(".publish-")] == []
    assert old["seq"] == 1


def test_a_failed_run_keeps_the_last_file_and_says_why_and_a_fenced_runner_writes_nothing(tmp_path, caplog):
    folder = cup_dir(tmp_path)
    folder.mkdir(parents=True)
    _cup(folder)
    threads = Held()
    good = board.Board(folder, thread_factory=threads, clock=lambda: T0)
    good.request()
    threads.run_all()

    def broken(events, cup):
        raise standings.StandingsError("a fill event (x) has price 'abc'")

    failing = board.Board(folder, thread_factory=threads, clock=lambda: T0 + MINUTE, compute=broken)
    with caplog.at_level(logging.ERROR, logger=board.logger.name):
        failing.request()
        threads.run_all()
    assert board.read(folder)["ts_ms"] == T0
    assert failing.view()["error"] == "The standings could not be worked out: a fill event (x) has price 'abc'"
    said = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert said == ["Kalshi Cup: the standings run failed"]

    fenced = board.Board(folder, thread_factory=threads, clock=lambda: T0 + HOUR, fence=lambda: True)
    assert fenced.write_once(seq=9) is None
    assert board.read(folder)["ts_ms"] == T0


def test_a_runner_given_no_thread_says_so_and_does_not_compute_on_the_caller(tmp_path, caplog):
    folder = cup_dir(tmp_path)
    folder.mkdir(parents=True)
    _cup(folder)
    calls = []
    worker = board.Board(folder, thread_factory=None, clock=lambda: T0, compute=lambda *args: calls.append(args))
    with caplog.at_level(logging.ERROR, logger=board.logger.name):
        worker.request()
    assert calls == [] and not (folder / board.STANDINGS_FILE).exists()
    assert worker.view()["error"] == ("The standings could not be started: the runner was given no thread to work "
                                      "out the standings on")
    assert worker.view()["busy"] is False


def test_the_standings_worker_runs_inside_the_lowered_priority_and_still_one_run_at_a_time(tmp_path):
    folder = cup_dir(tmp_path)
    folder.mkdir(parents=True)
    _cup(folder)
    steps = []

    @contextlib.contextmanager
    def lowered():
        steps.append("lowered")
        yield "below normal"
        steps.append("restored")

    def compute(events, cup):
        steps.append("run")
        return standings.standings(events, cup["rules"], says=rules_mod.says, target=cup["target"])

    threads = Held()
    worker = board.Board(folder, thread_factory=threads, clock=lambda: T0, compute=compute, priority=lowered)
    worker.request()
    worker.request()
    assert len(threads.queued) == 1, "a request while a run is queued or working never starts a second one"
    threads.run_all()
    assert steps == ["lowered", "run", "restored"]
    assert worker.priority == "below normal"


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows thread priority call")
def test_below_normal_lowers_the_calling_thread_on_windows_and_puts_it_back():
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentThread.restype = wintypes.HANDLE
    kernel32.GetThreadPriority.argtypes = (wintypes.HANDLE,)
    seen = {}

    def worker():
        seen["before"] = kernel32.GetThreadPriority(kernel32.GetCurrentThread())
        with board.below_normal() as applied:
            seen["applied"] = applied
            seen["inside"] = kernel32.GetThreadPriority(kernel32.GetCurrentThread())
        seen["after"] = kernel32.GetThreadPriority(kernel32.GetCurrentThread())

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(10)
    assert seen == {"before": 0, "applied": "below normal", "inside": -1, "after": 0}
