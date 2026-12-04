"""The Cup runner driven one second at a time: a fake clock, a fake feed whose ``live`` returns scripted
order-book rows, and a fake Kalshi client. Every test works in the cup folder of its own tmp_path; nothing opens
a socket or sleeps. The standings worker runs on a held thread the test runs by hand, except in the one test that
proves a slow standings run on a real thread (released by an Event) never holds up the tick."""
from __future__ import annotations

import copy
import json
import logging
import sys
import threading
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from plugins.kalshi_desk.cup import board, engine, rules, runner as runner_mod, standings
from plugins.kalshi_desk.cup.lock import OWNER_FILE, RunnerLock, cup_dir
from plugins.kalshi_desk.cup.store import CupStore
from plugins.kalshi_desk.cup.types import M15Call
from plugins.kalshi_desk.cup.windows import window_id

T0 = 1_796_256_000_000  # 2026-12-03T00:00:00Z
SECOND, MINUTE, HOUR = 1000, 60_000, 3_600_000
QUARTER = 15 * MINUTE
GB, MB = 1024 ** 3, 1024 ** 2
DEFAULTS = {rule["id"]: rule for rule in rules.load_default()}
GROUP = [DEFAULTS[rule_id] for rule_id in runner_mod.PRIMARY_GROUP]


def custom(rule_id, at, *, family="m15", side="yes", sizing=None):
    return {"schema": 1, "id": rule_id, "owner": "test", "control": False, "family": family,
            "entry": {"at": at, "side": side, "when": []}, "exits": [], "sizing": sizing or {"contracts": 10}}


OPEN_YES = custom("open-yes", {"open": True})
LATE_YES = custom("late-yes", {"left_s": 60})
HOURLY_YES = custom("hourly-yes", {"open": True}, family="hourly")
RULES = [OPEN_YES, LATE_YES, HOURLY_YES, *GROUP]


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def m15_ticker(closes_ms):
    return f"KXBTC15M-{iso(closes_ms)[11:16].replace(':', '')}"


def m15_id(closes_ms):
    return window_id("m15", closes_ms)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class Disk:
    def __init__(self, free=10 * GB):
        self.free = free

    def __call__(self, path):
        return type("Usage", (), {"free": self.free, "total": 100 * GB, "used": 100 * GB - self.free})()


def _text(value):
    return format(Decimal(value).quantize(Decimal("0.0001")), "f")


class FakeFeed:
    """The desk feed's members the runner uses. Every asked ticker has a book-derived row at ``price``, its book
    ``book_age_ms`` old; ``endpoints`` says whether the feed reads test data."""

    def __init__(self, clock):
        self.clock = clock
        self.touches, self.reads = [], []
        self.quotes_ok = True
        self.spot = "60050"
        self.price = ("0.49", "0.50")
        self.source = "book"
        self.book_age_ms = 100
        self.endpoints = {"test_data": False}

    def touch(self, ticker=None, tickers=(), books=(), priority_books=()):
        assert ticker is None and books == ()
        self.touches.append((tuple(tickers), tuple(priority_books)))

    def live(self, ticker=None, tickers=(), since_seq=None, owner=None, books=()):
        now = self.clock()
        self.reads.append(tuple(tickers))
        bid, ask = self.price
        markets = {}
        stale = self.book_age_ms > 3000
        for name in tickers:
            markets[name] = {
                "ticker": name, "line": 60000, "quote_source": "list" if stale else self.source,
                "quote_ts_ms": now - self.book_age_ms,
                "yes_bid_dollars": _text(bid), "yes_ask_dollars": _text(ask),
                "no_bid_dollars": _text(1 - Decimal(ask)), "no_ask_dollars": _text(1 - Decimal(bid)),
                "yes_bid_size": 100, "yes_ask_size": 100, "no_bid_size": 100, "no_ask_size": 100}
        held = {} if self.source != "book" else {
            name: dict({"ticker": name, "ts_ms": now - self.book_age_ms, "yes_bids": [], "no_bids": []},
                       **({"stale": True, "age_ms": self.book_age_ms} if stale else {})) for name in books}
        lane = {"mode": "poll", "every_ms": 1000, "age_ms": 300 if self.quotes_ok else 61_000,
                "ok": self.quotes_ok, "note": None if self.quotes_ok else "Kalshi read failed"}
        return {"server_ms": now, "feed": {"running": True, "kalshi": lane,
                                           "book": {"mode": "poll", "every_ms": 1000, "age_ms": 200, "ok": True,
                                                    "note": None},
                                           "spot": {"mode": "stream", "age_ms": 100, "ok": True, "note": None}},
                "spot": {"price": self.spot, "ts_ms": now - 100} if self.spot else None, "markets": markets,
                "books": held}


def m15_market(closes_ms, line=60000):
    return {"ticker": m15_ticker(closes_ms), "event_ticker": m15_ticker(closes_ms), "status": "active", "result": "",
            "floor_strike": line, "cap_strike": None, "strike_type": "greater_or_equal",
            "open_time": iso(closes_ms - QUARTER), "close_time": iso(closes_ms)}


class FakeClient:
    """Kalshi's public reads the runner makes, answered from scripted rows; every call is recorded."""

    def __init__(self, clock):
        self.clock = clock
        self.skew_ms = 0
        self.m15 = [m15_market(T0 + k * QUARTER) for k in range(8)]
        self.events = {"KXBTCD": [], "KXBTC": []}
        self.event_markets = {}
        self.results = {}
        self.calls = []

    def get_json_dated(self, path, query=None, timeout=None):
        self.calls.append((path, dict(query)))
        assert (path, query["series_ticker"], timeout) == ("/markets", "KXBTC15M", 5)
        low, high = query["min_close_ts"] * 1000, query["max_close_ts"] * 1000
        rows = [row for row in self.m15 if low <= _close(row) <= high]
        return {"markets": rows, "cursor": ""}, (self.clock() + self.skew_ms) // 1000 * 1000

    def get_json(self, path, query=None, timeout=None):
        self.calls.append((path, dict(query)))
        assert timeout == 5
        if path == "/events":
            return {"events": self.events[query["series_ticker"]]}
        if "event_ticker" in query:
            return {"markets": self.event_markets.get(query["event_ticker"], []), "cursor": ""}
        rows = []
        for name in query["tickers"].split(","):
            result, value = self.results.get(name, ("", None))
            rows.append({"ticker": name, "result": result, "expiration_value": value})
        return {"markets": rows}


def _close(row):
    return int(datetime.fromisoformat(row["close_time"]).timestamp() * 1000)


class Held:
    """A thread factory whose threads only run when the test says so: the standings worker's runs are visible
    as queued work, and the tick that queued them never ran them."""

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
            _name, target = self.queued.pop(0)
            target()


class Rig:
    def __init__(self, tmp_path, at=T0 - 2 * MINUTE, rule_set=RULES):
        self.folder = cup_dir(tmp_path)
        self.clock = Clock(at)
        self.feed = FakeFeed(self.clock)
        self.client = FakeClient(self.clock)
        self.disk = Disk()
        self.rules = rule_set
        self.workers = Held()
        self.runner = self.make()

    def make(self, *, started_ms=None, pid=4242, thread_factory=None, standings_threads=None,
             standings_compute=None):
        return runner_mod.Runner(self.folder, feed=self.feed, client=self.client, clock=self.clock,
                                 rules_loader=lambda: copy.deepcopy(self.rules), pid=pid,
                                 thread_factory=thread_factory,
                                 started_ms=self.clock() - HOUR if started_ms is None else started_ms,
                                 disk_usage=self.disk, git_sha="abc1234",
                                 standings_threads=standings_threads or self.workers,
                                 standings_compute=standings_compute)

    @property
    def store(self):
        return CupStore(self.folder, None)

    def post(self, command):
        return self.store.write_control(command)

    def tick(self, runner=None):
        (runner or self.runner).tick()

    def to(self, until, step=SECOND, runner=None):
        while self.clock.now < until:
            self.clock.now = min(self.clock.now + step, until)
            self.tick(runner)

    def start(self):
        """Owner at T0 - 2 min, cup started by a posted control at T0 - 1 min 58 s."""
        self.tick()
        self.post("start")
        self.clock.now += 2 * SECOND
        self.tick()
        return self.store.load_cup()

    def events(self, kind=None, **match):
        found = self.store.events()
        return [event for event in found if (kind is None or event["kind"] == kind)
                and all(event.get(key) == value for key, value in match.items())]

    def now_json(self):
        return json.loads((self.folder / "now.json").read_bytes())


# ---- 1. not started --------------------------------------------------------------------------------------------------

def test_not_started_holds_the_lock_reads_no_feed_and_a_second_start_is_refused(tmp_path):
    rig = Rig(tmp_path)
    rig.tick()
    rig.to(T0 - 2 * MINUTE + 10 * SECOND)

    assert rig.runner.is_owner
    assert (rig.feed.touches, rig.feed.reads, rig.client.calls) == ([], [], [])
    assert not (rig.folder / "events.jsonl").exists() and not (rig.folder / "cup.json").exists()
    assert rig.now_json()["status"] == "not started"

    rig.post("start")
    rig.to(rig.clock.now + 2 * SECOND)
    cup = rig.store.load_cup()
    assert (cup["target"], cup["starts_ms"], cup["fee_rate"], cup["git_sha"]) == (100, rig.clock.now, "0.07", "abc1234")
    assert (cup["primary"], cup["primary_group"], cup["control_seq"]) == (
        "gm-blackjack-a-early", list(runner_mod.PRIMARY_GROUP), 1)
    assert cup["engine_version"] == engine.ENGINE_VERSION
    assert cup["rules_sha256"] == rules.rules_sha256(RULES)
    frozen = (rig.folder / "cup.json").read_bytes()

    rig.post("start")
    rig.to(rig.clock.now + 2 * SECOND)
    assert (rig.folder / "cup.json").read_bytes() == frozen
    problems = {problem["code"]: problem for problem in rig.now_json()["problems"]}
    assert problems["start_refused"]["level"] == "amber"
    assert problems["start_refused"]["text"] == (f"Start refused: a cup is already here ({cup['id']}); archive it "
                                                 "before starting a new one")


def test_start_is_refused_in_plain_words_when_the_primary_group_is_missing(tmp_path):
    rig = Rig(tmp_path, rule_set=[OPEN_YES, *GROUP[1:]])
    rig.tick()
    rig.post("start")
    rig.to(rig.clock.now + 2 * SECOND)
    assert rig.store.load_cup() is None
    assert [(problem["code"], problem["text"]) for problem in rig.now_json()["problems"]] == [
        ("start_refused", "Start refused: the rules have no gm-blackjack-a-early, and the cup's primary player is "
                          "that group.")]


# ---- 2. admission ----------------------------------------------------------------------------------------------------

def test_a_window_open_at_start_is_not_admitted_and_the_next_is_admitted_at_its_open_as_n_1(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0)

    opens = rig.events("window_open")
    assert [(event["window"], event["n"], event["opens_ms"], event["ts_ms"]) for event in opens] == [
        (m15_id(T0 + QUARTER), 1, T0, T0)]
    assert opens[0]["legs"] == [{"ticker": m15_ticker(T0 + QUARTER), "role": "m15", "line": "60000", "cap": None}]
    books = rig.feed.touches[-1][1]
    assert books == (m15_ticker(T0 + QUARTER),)


# ---- 3. hourly legs --------------------------------------------------------------------------------------------------

def _hourly_markets(client, closes_ms):
    strike_event, range_event = f"KXBTCD-{closes_ms}", f"KXBTC-{closes_ms}"
    client.events = {"KXBTCD": [{"event_ticker": strike_event, "strike_date": iso(closes_ms)}],
                     "KXBTC": [{"event_ticker": range_event, "strike_date": iso(closes_ms)}]}
    strikes = [{"ticker": f"{strike_event}-T{line}", "event_ticker": strike_event, "status": "active",
                "floor_strike": line, "strike_type": "greater", "close_time": iso(closes_ms)}
               for line in (59900, 60000, 60100)]
    brackets = [{"ticker": f"{range_event}-B{low}", "event_ticker": range_event, "status": "active",
                 "floor_strike": low, "cap_strike": f"{low + 99}.99", "strike_type": "between",
                 "close_time": iso(closes_ms)} for low in (59900, 60000, 60100)]
    client.event_markets = {strike_event: strikes, range_event: brackets}
    return strike_event, range_event


def test_hourly_legs_are_picked_once_from_spot_at_the_open_and_written_in_window_open(tmp_path):
    rig = Rig(tmp_path)
    strike_event, range_event = _hourly_markets(rig.client, T0 + HOUR)
    rig.start()
    rig.to(T0)
    rig.feed.spot = "61000"
    rig.to(T0 + 20 * SECOND)

    hourly = rig.events("window_open", family="hourly")
    assert len(hourly) == 1
    assert (hourly[0]["window"], hourly[0]["n"]) == ("hourly:20261203T0100Z", 2), "the quarter hour is n 1"
    # spot 60050 at the open: the 60000 and 60100 strikes tie, so the lower; the bracket holding it and both sides
    assert hourly[0]["legs"] == [
        {"ticker": f"{strike_event}-T60000", "role": "strike", "line": "60000", "cap": None},
        {"ticker": f"{range_event}-B59900", "role": "bracket_low", "line": "59900", "cap": "59999.99"},
        {"ticker": f"{range_event}-B60000", "role": "bracket_mid", "line": "60000", "cap": "60099.99"},
        {"ticker": f"{range_event}-B60100", "role": "bracket_high", "line": "60100", "cap": "60199.99"}]
    assert rig.events("decision", strategy="hourly-yes")[0]["ticker"] == f"{strike_event}-T60000"


def test_no_spot_at_the_hourly_open_voids_it_and_admits_nothing(tmp_path):
    rig = Rig(tmp_path)
    _hourly_markets(rig.client, T0 + HOUR)
    rig.start()
    rig.to(T0 - SECOND)
    rig.feed.spot = None
    rig.to(T0 + 5 * SECOND)

    hourly = [event for event in rig.events() if event.get("window") == "hourly:20261203T0100Z"]
    assert [(event["kind"], event.get("n"), event.get("legs"), event.get("reason")) for event in hourly] == [
        ("window_open", None, [], None), ("void", None, None, "no spot at open"), ("window_close", None, None, None)]
    assert [event["n"] for event in rig.events("window_open") if event["n"] is not None] == [1]


# ---- 4. decide on t, fill on t+1, replay appends nothing ---------------------------------------------------------------

def test_a_decision_on_one_tick_fills_on_the_next_and_replaying_the_same_ticks_appends_nothing(tmp_path, monkeypatch):
    rig = Rig(tmp_path)
    rig.start()
    seen = []
    advance = engine.advance

    def recording(window, playing, states, ticks, known):
        seen.append((len(rig.store.events()), window, playing, copy.deepcopy(states), ticks, known))
        return advance(window, playing, states, ticks, known)

    monkeypatch.setattr(runner_mod.engine, "advance", recording)
    rig.to(T0 + 3 * SECOND)

    decision, = rig.events("decision", strategy="open-yes")
    fill, = rig.events("fill", strategy="open-yes")
    assert (decision["ts_ms"], decision["price"], decision["unscored_own_windows"]) == (T0, "0.5000", 0)
    assert (fill["ts_ms"], fill["price"], fill["decision"]) == (T0 + SECOND, "0.5000", decision["id"])
    before = (rig.folder / "events.jsonl").read_bytes()
    assert len(seen) == 4

    # The same ticks again, each from the log as it stood when it first ran: every event already has its id.
    stored = rig.store.events()
    for count, window, playing, states, ticks, known in seen:
        rig.runner.log = runner_mod._Log(stored[:count])
        _states, events = advance(window, playing, states, ticks, known)
        rig.runner._append_engine(events, window, {rule["id"]: rule for rule in playing})
    assert (rig.folder / "events.jsonl").read_bytes() == before


# ---- 5. kill and restart ---------------------------------------------------------------------------------------------

def _kill(rig):
    """The process died: the OS drops its byte lock; nothing else is written."""
    rig.runner.lock.release()


def test_a_kill_after_the_fill_keeps_the_position_logs_the_gap_and_settles_once(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0 + SECOND)
    _kill(rig)
    rig.clock.now = T0 + 12 * SECOND
    second = rig.make(pid=5151)
    rig.tick(second)

    gap, = rig.events("runner_gap")
    assert (gap["from_ms"], gap["to_ms"]) == (T0 + SECOND, T0 + 12 * SECOND)
    held = second.open[m15_id(T0 + QUARTER)].states["open-yes"].legs[0]
    assert (held.position.contracts, held.position.entry, held.pending) == (10, Decimal("0.5000"), None)
    row, = [row for row in rig.now_json()["windows"][0]["strategies"] if row["id"] == "open-yes"]
    assert {key: row[key] for key in ("id", "state", "side", "contracts", "entry_price", "why", "gap", "bid")} == {
        "id": "open-yes", "state": "holding", "side": "yes", "contracts": 10, "entry_price": "0.5000",
        "why": "holding to the close", "gap": True, "bid": "0.4900"}

    rig.client.results[m15_ticker(T0 + QUARTER)] = ("yes", "60123.45")
    rig.to(T0 + QUARTER + MINUTE, step=15 * SECOND, runner=second)
    assert len(rig.events("fill", strategy="open-yes")) == 1
    settle, = rig.events("settle")
    assert (settle["result"], settle["expiration_value"]) == ("yes", "60123.45")
    table = standings.standings(rig.store.events(), RULES, says=rules.says, target=100)["tables"]["m15"]
    row = next(row for row in table if row["id"] == "open-yes")
    assert (row["windows"], row["trades"], row["net_cc"]) == (1, 1, 100_000 - 50_000 - 1750)


def test_a_kill_between_decision_and_fill_never_fills_across_the_gap(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0)
    _kill(rig)
    rig.clock.now = T0 + 9 * SECOND
    second = rig.make(pid=5151)
    rig.tick(second)
    rig.to(T0 + 11 * SECOND, runner=second)

    assert [(event["kind"], event.get("reason")) for event in rig.events(strategy="open-yes")] == [
        ("decision", None), ("skip", "stale")]
    assert rig.events("skip", strategy="open-yes")[0]["ladder_contracts"] == 10


# ---- 6. a window that opened during the gap ----------------------------------------------------------------------------

def test_a_window_that_opened_during_the_gap_is_not_admitted(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0 - 10 * SECOND)
    _kill(rig)
    rig.clock.now = T0 + 20 * SECOND
    second = rig.make(pid=5151)
    rig.tick(second)
    rig.to(T0 + QUARTER - SECOND, step=15 * SECOND, runner=second)
    rig.clock.now = T0 + QUARTER
    rig.tick(second)

    assert len(rig.events("runner_gap")) == 1
    assert [(event["window"], event["n"]) for event in rig.events("window_open")] == [(m15_id(T0 + 2 * QUARTER), 1)]


# ---- 7. settlement -----------------------------------------------------------------------------------------------------

def test_settle_from_the_market_result_then_late_amber_then_void_after_a_day(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0 + QUARTER, step=15 * SECOND)
    rig.to(T0 + 2 * QUARTER, step=15 * SECOND)
    first, second = m15_ticker(T0 + QUARTER), m15_ticker(T0 + 2 * QUARTER)
    rig.client.results[first] = ("no", "59990.01")
    rig.to(T0 + 2 * QUARTER + MINUTE, step=15 * SECOND)

    settle, = rig.events("settle")
    assert {key: settle[key] for key in ("window", "ticker", "result", "expiration_value")} == {
        "window": m15_id(T0 + QUARTER), "ticker": first, "result": "no", "expiration_value": "59990.01"}
    assert settle["settled_ms"] == settle["ts_ms"] and T0 + 2 * QUARTER < settle["settled_ms"] <= T0 + 2 * QUARTER + MINUTE

    rig.to(T0 + 3 * QUARTER + MINUTE, step=15 * SECOND)
    late, = [event for event in rig.events("problem") if event.get("code") == "settle_late"]
    assert (late["window"], late["level"]) == (m15_id(T0 + 2 * QUARTER), "amber")
    assert second not in rig.client.results

    rig.clock.now = T0 + 2 * QUARTER + 24 * HOUR + MINUTE
    rig.tick()
    voided = [event for event in rig.events("void") if event["window"] == m15_id(T0 + 2 * QUARTER)]
    assert [(event["strategy"], event["reason"]) for event in voided] == [(None, "no result")]


# ---- 8. feed outage ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("dead_s, voided", [(61, True), (59, False)])
def test_the_quotes_lane_dead_over_60_s_before_the_last_entry_voids_the_window(tmp_path, dead_s, voided):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0 + 100 * SECOND - SECOND)
    rig.feed.quotes_ok = False
    rig.to(T0 + 99 * SECOND + dead_s * SECOND)
    rig.feed.quotes_ok = True
    rig.to(T0 + 200 * SECOND)

    voids = [(event["strategy"], event["reason"]) for event in rig.events("void")]
    assert voids == ([(None, "feed outage")] if voided else [])


# ---- 9 and 10. what is known at a tick -----------------------------------------------------------------------------------

HOUR_WINDOW = engine.Window(id="hourly:20261203T0100Z", family="hourly", opens_ms=T0, closes_ms=T0 + HOUR,
                            legs=(), n=2)


def _opened(window, family, opens, closes, n, ticker):
    return {"id": f"{window}|-|window_open|0", "kind": "window_open", "window": window, "family": family,
            "opens_ms": opens, "closes_ms": closes, "n": n, "ts_ms": opens,
            "legs": [{"ticker": ticker, "role": "m15" if family == "m15" else "strike", "line": "60000", "cap": None}]}


def _decided(window, strategy, side, ts, n=0):
    return {"id": f"{window}|{strategy}|decision|{n}", "kind": "decision", "window": window, "strategy": strategy,
            "ticker": "K", "action": "buy", "side": side, "contracts": 10, "price": "0.5000", "why": "entry",
            "tick_ts_ms": ts, "ts_ms": ts, "state": {}}


def test_m15_calls_hold_only_this_strategys_own_calls_decided_by_the_tick_slotted_by_quarter():
    events = []
    for slot in range(4):
        window = m15_id(T0 + (slot + 1) * QUARTER)
        events.append(_opened(window, "m15", T0 + slot * QUARTER, T0 + (slot + 1) * QUARTER, slot + 1, f"K{slot}"))
    outside = m15_id(T0)
    events.append(_opened(outside, "m15", T0 - QUARTER, T0, 9, "KX"))
    events += [_decided(m15_id(T0 + QUARTER), "a", "yes", T0 + 3 * MINUTE),
               _decided(m15_id(T0 + QUARTER), "b", "no", T0 + 3 * MINUTE),
               _decided(m15_id(T0 + 3 * QUARTER), "a", "no", T0 + 33 * MINUTE),
               _decided(m15_id(T0 + 4 * QUARTER), "a", "yes", T0 + 48 * MINUTE),
               _decided(outside, "a", "yes", T0 - 12 * MINUTE)]
    log = runner_mod._Log(events)

    assert log.m15_calls("a", HOUR_WINDOW, T0 + 40 * MINUTE) == (
        M15Call(0, m15_id(T0 + QUARTER), "yes", T0 + 3 * MINUTE),
        M15Call(2, m15_id(T0 + 3 * QUARTER), "no", T0 + 33 * MINUTE))
    assert log.m15_calls("b", HOUR_WINDOW, T0 + 40 * MINUTE) == (
        M15Call(0, m15_id(T0 + QUARTER), "no", T0 + 3 * MINUTE),)
    assert log.m15_calls("a", HOUR_WINDOW, T0 + 3 * MINUTE - 1) == ()


def test_results_leave_out_a_window_settled_after_the_tick_so_the_ladder_is_unchanged_until_then():
    window = m15_id(T0 + QUARTER)
    decision = _decided(window, "lad", "yes", T0)
    fill = {"id": f"{window}|lad|fill|0", "kind": "fill", "window": window, "strategy": "lad", "ticker": "K0",
            "action": "buy", "side": "yes", "contracts": 10, "price": "0.5000", "fee_cc": 1750, "why": "entry",
            "tick_ts_ms": T0 + SECOND, "ts_ms": T0 + SECOND, "decision": decision["id"]}
    settled_ms = T0 + QUARTER + 5 * MINUTE
    events = [_opened(window, "m15", T0, T0 + QUARTER, 1, "K0"), decision, fill,
              {"id": f"{window}|-|window_close|0", "kind": "window_close", "window": window, "ts_ms": T0 + QUARTER},
              {"id": f"{window}|-|settle|0", "kind": "settle", "window": window, "ticker": "K0", "result": "no",
               "expiration_value": "59000", "settled_ms": settled_ms, "ts_ms": settled_ms}]
    log = runner_mod._Log(events)
    lad = custom("lad", {"open": True}, sizing={"contracts": 10, "after_loss": {"mult": 2, "cap": 80}})

    assert log.results("lad", "m15", settled_ms - 1) == ()
    assert engine.ladder(lad, log.results("lad", "m15", settled_ms - 1)) == (10, False)
    assert log.unscored("lad", "m15", settled_ms - 1) == 1
    assert log.results("lad", "m15", settled_ms) == (-51_750,)
    assert engine.ladder(lad, log.results("lad", "m15", settled_ms)) == (20, False)
    assert log.unscored("lad", "m15", settled_ms) == 0
    assert log.results("lad", "hourly", settled_ms) == ()
    assert log.last_result("m15", settled_ms - 1) is None and log.last_result("m15", settled_ms) == "no"


# ---- 11. the target ------------------------------------------------------------------------------------------------------

def test_admission_stops_at_scored_plus_in_flight_and_the_finished_cup_stops_watching_the_feed(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_mod, "TARGET", 2)
    rig = Rig(tmp_path, at=T0 - 2 * MINUTE)
    rig.tick()
    rig.post("start")
    rig.to(T0 - 105 * SECOND, step=15 * SECOND)
    for k in range(1, 4):
        rig.client.results[m15_ticker(T0 + k * QUARTER)] = ("yes", "60100")
    rig.to(T0 + 2 * QUARTER + 5 * MINUTE, step=15 * SECOND)

    assert [(event["window"], event["n"]) for event in rig.events("window_open")] == [
        (m15_id(T0 + QUARTER), 1), (m15_id(T0 + 2 * QUARTER), 2)]
    assert rig.now_json()["status"] == "finished"
    assert (rig.now_json()["scored"], rig.now_json()["in_flight"]) == (2, 0)
    touches, reads = len(rig.feed.touches), len(rig.feed.reads)
    rig.to(T0 + 3 * QUARTER + MINUTE, step=15 * SECOND)
    assert (len(rig.feed.touches), len(rig.feed.reads)) == (touches, reads)
    assert len(rig.events("window_open")) == 2


# ---- 12. pause and resume ------------------------------------------------------------------------------------------------

def test_pause_stops_admission_the_open_window_still_settles_and_resume_admits_again(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0 + 5 * MINUTE, step=15 * SECOND)
    rig.post("pause")
    rig.client.results[m15_ticker(T0 + QUARTER)] = ("yes", "60100")
    rig.to(T0 + QUARTER + 2 * MINUTE, step=15 * SECOND)
    assert rig.now_json()["status"] == "paused" and rig.now_json()["paused"] is True
    rig.post("resume")
    rig.to(T0 + 2 * QUARTER, step=15 * SECOND)

    assert [(event["window"], event["n"]) for event in rig.events("window_open")] == [
        (m15_id(T0 + QUARTER), 1), (m15_id(T0 + 3 * QUARTER), 2)]
    assert [event["window"] for event in rig.events("settle")] == [m15_id(T0 + QUARTER)]
    assert rig.now_json()["status"] == "running"


# ---- 13. fencing and standby -----------------------------------------------------------------------------------------------

def test_a_fenced_owner_writes_nothing_more_and_releases_and_a_young_standby_waits(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0 + 2 * SECOND)
    owner = json.loads((rig.folder / OWNER_FILE).read_bytes())
    (rig.folder / OWNER_FILE).write_text(json.dumps(dict(owner, epoch=owner["epoch"] + 1, pid=9999)))
    before = (rig.folder / "events.jsonl").read_bytes()

    rig.to(T0 + 4 * SECOND)
    assert not rig.runner.is_owner and not rig.runner.lock.held
    assert (rig.folder / "events.jsonl").read_bytes() == before

    young = rig.make(started_ms=rig.clock.now - 10 * SECOND, pid=7070)
    rig.runner = young
    rig.to(rig.clock.now + 19 * SECOND)
    assert not young.is_owner, "a process under 30 s old never takes the lock"
    rig.to(rig.clock.now + 2 * SECOND)
    assert young.is_owner
    assert json.loads((rig.folder / OWNER_FILE).read_bytes())["pid"] == 7070
    assert RunnerLock(rig.folder).try_acquire() is False


# ---- 14. clock skew --------------------------------------------------------------------------------------------------------

def test_clock_skew_over_2_s_stops_new_decisions_with_a_red_problem_until_it_is_back(tmp_path):
    rig = Rig(tmp_path)
    rig.client.skew_ms = 5000
    rig.start()
    rig.to(T0 + 10 * SECOND)
    problems = {problem["code"]: problem for problem in rig.now_json()["problems"]}
    assert problems["clock_skew"]["level"] == "red"
    assert rig.events("decision", strategy="open-yes") == []
    logged, = [event for event in rig.events("problem") if event["code"] == "clock_skew"]
    assert logged["level"] == "red"

    rig.client.skew_ms = 0
    rig.to(T0 + QUARTER - 50 * SECOND)
    assert "clock_skew" not in {problem["code"] for problem in rig.now_json()["problems"]}
    assert [(event["kind"], event["reason"]) for event in rig.events("skip", strategy="open-yes")] == [
        ("skip", "stale")]
    decision, = rig.events("decision", strategy="late-yes")
    assert decision["ts_ms"] == T0 + QUARTER - 60 * SECOND


# ---- 15. disk ----------------------------------------------------------------------------------------------------------------

def test_a_low_disk_halts_with_the_reason_and_admits_no_window(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.disk.free = 100 * MB
    rig.to(T0 + 3 * SECOND)

    assert rig.events("window_open") == []
    now = rig.now_json()
    reason = "halted: disk has 100 MB free, under the 500 MB floor"
    assert now["status"] == reason
    assert [(problem["code"], problem["level"], problem["text"]) for problem in now["problems"]] == [
        ("halted", "red", reason)]


# ---- 16. now.json ------------------------------------------------------------------------------------------------------------

def test_now_json_has_its_shape_and_is_written_every_2_s(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0 + 2 * SECOND)
    now = rig.now_json()

    assert now["ts_ms"] == T0 + 2 * SECOND
    assert set(now) == {"ts_ms", "epoch", "pid", "status", "paused", "scored", "in_flight", "closed", "target",
                        "standings", "feed", "test_data", "problems", "windows"}
    assert (now["epoch"], now["pid"], now["status"], now["paused"], now["scored"], now["in_flight"], now["closed"],
            now["target"], now["problems"]) == (1, 4242, "running", False, 0, 1, 0, 100, [])
    assert now["standings"] == {"ts_ms": None, "as_of_window": None, "ms": None, "busy": True, "error": None}
    assert now["feed"]["quotes"]["ok"] is True and set(now["feed"]) == {
        "quotes", "book", "spot", "books_needed", "books_fresh", "books_missing", "oldest_book_age_ms"}
    assert {key: now["feed"][key] for key in ("books_needed", "books_fresh", "books_missing", "oldest_book_age_ms")} == {
        "books_needed": 1, "books_fresh": 1, "books_missing": 0, "oldest_book_age_ms": 100}
    assert now["test_data"] is False
    window, = now["windows"]
    assert {key: window[key] for key in ("id", "family", "n", "opens_ms", "closes_ms", "left_s", "void")} == {
        "id": m15_id(T0 + QUARTER), "family": "m15", "n": 1, "opens_ms": T0, "closes_ms": T0 + QUARTER,
        "left_s": 898, "void": False}
    assert window["legs"] == [{"ticker": m15_ticker(T0 + QUARTER), "role": "m15", "line": "60000",
                               "yes_bid": "0.4900", "yes_ask": "0.5000", "no_bid": "0.5000", "no_ask": "0.5100"}]
    rows = {row["id"]: row for row in window["strategies"]}
    assert set(rows) == {"open-yes", "late-yes", *runner_mod.PRIMARY_GROUP}
    decided = rig.events("decision", strategy="open-yes")[0]
    fee = rig.events("fill", strategy="open-yes")[0]["fee_cc"]
    assert rows["open-yes"] == {
        "id": "open-yes", "state": "holding", "side": "yes", "contracts": 10, "entry_price": "0.5000",
        "why": "holding to the close", "gap": False, "at_risk_cc": 50_000 + fee, "pnl_at_bid_cc": -1000 - fee,
        "bid": "0.4900", "last": {"kind": "decision", "ts_ms": decided["ts_ms"], "why": "entry", "action": "buy",
                                  "side": "yes", "contracts": 10, "price": "0.5000"},
        "waiting_for": None, "entry_ms": None, "next_bet": None}
    assert rows["late-yes"] == {
        "id": "late-yes", "state": "waiting", "side": None, "contracts": 0, "entry_price": None,
        "why": "waiting for its moment", "gap": False, "at_risk_cc": 0, "pnl_at_bid_cc": None, "bid": None,
        "last": None, "waiting_for": "time", "entry_ms": T0 + QUARTER - MINUTE, "next_bet": 10}

    rig.to(T0 + 3 * SECOND)
    assert rig.now_json()["ts_ms"] == T0 + 2 * SECOND
    rig.to(T0 + 4 * SECOND)
    assert rig.now_json()["ts_ms"] == T0 + 4 * SECOND


def test_a_listed_quote_never_makes_a_tick(tmp_path):
    rig = Rig(tmp_path)
    rig.feed.source = "list"
    rig.start()
    rig.to(T0 + 5 * SECOND)
    assert rig.events("decision") == []
    assert rig.events("fill") == []
    path = rig.folder / "paths" / f"{m15_id(T0 + QUARTER).replace(':', '_')}.jsonl"
    assert json.loads(path.read_bytes().splitlines()[0])["legs"][m15_ticker(T0 + QUARTER)]["quote_source"] == "list"


# ---- 17. one thread per process ------------------------------------------------------------------------------------------------

class _Thread:
    def __init__(self, target, name):
        self.target, self.name, self.started = target, name, False

    def start(self):
        self.started = True

    def is_alive(self):
        return False


def test_ensure_running_twice_starts_one_thread_and_unload_releases(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_mod, "_PROCESS", {"runner": None, "thread": None, "stop": None})
    made = []

    def factory(target, name):
        made.append(_Thread(target, name))
        return made[-1]

    rig = Rig(tmp_path)

    def build(thread_factory):
        rig.runner._thread_factory = thread_factory
        return rig.runner

    unloads = []
    ctx = type("Ctx", (), {"on_unload": lambda self, callback: unloads.append(callback)})()
    first = runner_mod.ensure_running(ctx, thread_factory=factory, runner_factory=build)
    second = runner_mod.ensure_running(thread_factory=factory, runner_factory=build)

    assert first is second is rig.runner
    assert [(thread.name, thread.started) for thread in made] == [(runner_mod.THREAD_NAME, True)]
    rig.tick()
    assert rig.runner.lock.held
    unloads[0]()
    assert not rig.runner.lock.held and runner_mod._PROCESS["thread"] is None


def test_a_failing_spawn_context_thread_import_logs_and_does_not_raise(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(runner_mod, "_PROCESS", {"runner": None, "thread": None, "stop": None})
    monkeypatch.setitem(sys.modules, "agent.memory_provider", None)
    rig = Rig(tmp_path)

    with caplog.at_level(logging.ERROR, logger=runner_mod.logger.name):
        assert runner_mod.ensure_running(runner_factory=lambda factory: rig.make(thread_factory=factory)) is None
    said = [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert [record.getMessage() for record in said] == [
        "Kalshi Cup runner did not start; the cup will not run in this process"]
    assert said[0].exc_info[0] is ModuleNotFoundError
    assert runner_mod._PROCESS["thread"] is None


def test_register_starts_the_runner_with_the_plugin_context_and_survives_its_failure(monkeypatch, caplog):
    import plugins.kalshi_desk as desk
    monkeypatch.setattr(desk, "materialize_desktop_half", lambda: None)
    tools, started = [], []
    ctx = type("Ctx", (), {"register_tool": lambda self, **kwargs: tools.append(kwargs["name"])})()
    monkeypatch.setattr(runner_mod, "ensure_running", started.append)
    desk.register(ctx)
    assert started == [ctx] and tools

    def broken(ctx):
        raise RuntimeError("no root")

    monkeypatch.setattr(runner_mod, "ensure_running", broken)
    with caplog.at_level(logging.ERROR, logger=desk.logger.name):
        desk.register(ctx)
    said = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert said == [
        "Kalshi Cup runner hook failed; the desk's tools are registered without it"]


def test_the_feed_adapter_asks_for_books_on_the_open_legs_and_quotes_on_both():
    calls = []

    class Feed:
        def touch(self, **kwargs):
            calls.append(("touch", kwargs))

        def live(self, **kwargs):
            calls.append(("live", kwargs))
            return {}

    adapter = runner_mod.FeedAdapter(Feed())
    adapter.watch(["A", "B", "A"], ["C"])
    adapter.read(["A", "B", "C", "A"], ["A", "B", "A"])
    assert calls == [("touch", {"tickers": ("A", "B", "C"), "priority_books": ("A", "B")}),
                     ("live", {"tickers": ("A", "B", "C"), "books": ("A", "B")})]


def test_the_git_sha_is_read_from_the_checkout_files(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git" / "refs" / "heads").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (repo / ".git" / "refs" / "heads" / "main").write_text("a" * 40 + "\n")
    (repo / "plugins").mkdir()
    assert runner_mod.read_git_sha(repo / "plugins") == "a" * 40
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/gone\n")
    (repo / ".git" / "packed-refs").write_text(f"# pack-refs\n{'b' * 40} refs/heads/gone\n")
    assert runner_mod.read_git_sha(repo / "plugins") == "b" * 40


# ---- 18. standings.json, worked out off the tick ---------------------------------------------------------------------------

def _standings_file(rig):
    return json.loads((rig.folder / board.STANDINGS_FILE).read_bytes())


def test_standings_json_is_written_off_the_tick_at_start_after_a_close_a_score_and_a_restart(tmp_path):
    runs = []

    def compute(events, cup):
        runs.append(len(events))
        return standings.standings(events, cup["rules"], says=rules.says, target=cup["target"])

    rig = Rig(tmp_path)
    rig.runner = rig.make(standings_compute=compute)
    rig.start()
    assert runs == [] and not (rig.folder / board.STANDINGS_FILE).exists(), "the tick only asked for a run"
    assert [name for name, _target in rig.workers.queued] == [board.THREAD_NAME]
    rig.workers.run_all()
    first = _standings_file(rig)
    assert (first["cup_id"], first["scored"], first["closed"], first["in_flight"], first["windows"]) == (
        rig.store.load_cup()["id"], 0, 0, 0, [])
    assert set(first["tables"]) == {"combined", "m15", "hourly"} and len(runs) == 1
    rig.to(rig.clock.now + 2 * SECOND)
    assert rig.now_json()["standings"] == {"ts_ms": first["ts_ms"], "as_of_window": 0, "ms": first["standings_ms"],
                                           "busy": False, "error": None}

    rig.to(T0 + 2 * SECOND)
    rig.to(T0 + QUARTER - SECOND, step=15 * SECOND)
    rig.to(T0 + QUARTER + 5 * SECOND)
    assert len(runs) == 1 and len(rig.workers.queued) == 1, "the close asked once more; nothing ran on the tick"
    rig.workers.run_all()
    closed = _standings_file(rig)
    assert (closed["scored"], closed["closed"], closed["in_flight"]) == (0, 1, 2)
    assert [(window["id"], window["closed"], window["scored"]) for window in closed["windows"]] == [
        (m15_id(T0 + QUARTER), True, False), (m15_id(T0 + 2 * QUARTER), False, False)]

    rig.client.results[m15_ticker(T0 + QUARTER)] = ("yes", "60100")
    rig.to(T0 + QUARTER + MINUTE, step=5 * SECOND)
    assert len(rig.workers.queued) == 1, "the window being scored asked for a run"
    rig.workers.run_all()
    scored = _standings_file(rig)
    assert (scored["scored"], scored["closed"], scored["in_flight"]) == (1, 1, 1)
    row = next(row for row in scored["tables"]["m15"] if row["id"] == "open-yes")
    assert (row["windows"], row["trades"], row["net_cc"]) == (1, 1, 100_000 - 50_000 - 1750)
    assert len(runs) == 3

    _kill(rig)
    rig.clock.now += 12 * SECOND
    second = rig.make(pid=5151, standings_compute=compute)
    rig.tick(second)
    assert second.is_owner and len(rig.workers.queued) == 1, "a runner that takes over asks for a run"
    rig.workers.run_all()
    restarted = _standings_file(rig)
    assert (restarted["ts_ms"], restarted["scored"], len(runs)) == (rig.clock.now, 1, 4)


def test_a_slow_standings_run_never_holds_up_the_tick(tmp_path):
    began, release = threading.Event(), threading.Event()
    workers = []

    def slow(events, cup):
        began.set()
        assert release.wait(30), "the test never released the standings run"
        return standings.standings(events, cup["rules"], says=rules.says, target=cup["target"])

    def real(target, name):
        workers.append(threading.Thread(target=target, name=name, daemon=True))
        return workers[-1]

    rig = Rig(tmp_path)
    rig.runner = rig.make(standings_threads=real, standings_compute=slow)
    rig.start()
    assert began.wait(30), "the start asked for a run on the worker thread"
    rig.to(T0 + 30 * SECOND)

    assert rig.now_json()["ts_ms"] == T0 + 30 * SECOND, "every second's work went on while the standings ran"
    assert rig.events("fill", strategy="open-yes"), "and the players traded"
    assert rig.now_json()["standings"]["busy"] is True
    assert not (rig.folder / board.STANDINGS_FILE).exists()
    release.set()
    workers[0].join(30)
    assert not workers[0].is_alive()
    assert _standings_file(rig)["scored"] == 0
    assert [thread.name for thread in workers] == [board.THREAD_NAME]


# ---- 19. the join: ticks only from fresh books, books the cup needs, test data ---------------------------------------------

def _row(source, age, now, **extra):
    return {"ticker": "K", "quote_source": source, "quote_ts_ms": now - age, "yes_bid_dollars": "0.4900",
            "yes_ask_dollars": "0.5000", "no_bid_dollars": "0.5000", "no_ask_dollars": "0.5100", "yes_bid_size": 10,
            "yes_ask_size": 10, "no_bid_size": 10, "no_ask_size": 10, **extra}


def test_a_tick_is_built_only_from_a_book_priced_row_that_is_not_stale():
    from plugins.kalshi_desk.cup.types import Leg, Window
    window = Window(id=m15_id(T0 + QUARTER), family="m15", opens_ms=T0, closes_ms=T0 + QUARTER,
                    legs=(Leg("K", "m15", Decimal(60000), None),), n=1)
    now = T0 + SECOND
    tick = runner_mod.tick_from(_row("book", 300, now), window.legs[0], window, now, now, Decimal(60050), 100)
    assert (tick.ticker, tick.yes_ask, tick.yes_ask_size, tick.quote_age_ms) == ("K", Decimal("0.5000"), Decimal(10), 300)
    for row in (_row("list", 300, now), _row("book", 4000, now, stale=True, age_ms=4000), _row(None, 300, now), None,
                {k: v for k, v in _row("book", 300, now).items() if k != "quote_ts_ms"}):
        assert runner_mod.tick_from(row, window.legs[0], window, now, now, Decimal(60050), 100) is None, row


@pytest.mark.parametrize(("book_age_ms", "reason"), [(2500, "stale"), (4000, "no quote")])
def test_a_leg_without_a_fresh_book_makes_no_trade_and_the_skip_is_the_engines_own(tmp_path, book_age_ms, reason):
    rig = Rig(tmp_path)
    rig.feed.book_age_ms = book_age_ms
    rig.start()
    rig.to(T0 + QUARTER + 5 * SECOND, step=5 * SECOND)
    assert rig.events("decision") == [] and rig.events("fill") == []
    # a book 2.5 s old still prices the row and the engine finds it stale; past 3 s the row is listed, no tick is
    # made, and the engine closes the window with its own "no quote"
    assert {(event["strategy"], event["reason"]) for event in rig.events("skip")} == {
        (rule["id"], reason) for rule in RULES if rule["family"] in ("m15", "both")}
    assert not any("list" in event["reason"] for event in rig.events("skip"))


def test_a_book_stale_over_5_s_is_a_red_problem_with_the_count_and_clears_when_fresh(tmp_path):
    rig = Rig(tmp_path)
    rig.start()
    rig.to(T0 + 10 * SECOND)
    rig.feed.book_age_ms = 4000
    rig.to(T0 + 15 * SECOND)
    assert "books_stale" not in {problem["code"] for problem in rig.now_json()["problems"]}, "5 s is not over 5 s"
    rig.to(T0 + 17 * SECOND)
    now = rig.now_json()
    problem, = [problem for problem in now["problems"] if problem["code"] == "books_stale"]
    assert (problem["level"], problem["text"]) == ("red", "Not trading: 1 of 1 order books are stale")
    assert {key: now["feed"][key] for key in ("books_needed", "books_fresh", "books_missing", "oldest_book_age_ms")} == {
        "books_needed": 1, "books_fresh": 0, "books_missing": 0, "oldest_book_age_ms": 4000}
    rig.feed.book_age_ms = 100
    rig.to(T0 + 19 * SECOND)
    assert "books_stale" not in {problem["code"] for problem in rig.now_json()["problems"]}
    assert rig.now_json()["feed"]["books_fresh"] == 1


def _two_hours_of_markets(client):
    events, markets = {"KXBTCD": [], "KXBTC": []}, {}
    for closes in (T0 + HOUR, T0 + 2 * HOUR):
        _hourly_markets(client, closes)
        for series in events:
            events[series] += client.events[series]
        markets.update(client.event_markets)
    client.events, client.event_markets = events, markets


def test_the_worst_case_is_ten_books_in_the_30_s_before_the_top_of_the_hour(tmp_path):
    rig = Rig(tmp_path)
    _two_hours_of_markets(rig.client)
    rig.start()
    rig.to(T0 + 5 * SECOND)
    assert rig.now_json()["feed"]["books_needed"] == 5, "the open quarter hour and the open hour's four legs"
    rig.to(T0 + 15 * SECOND)
    rig.to(T0 + HOUR - 30 * SECOND, step=15 * SECOND)
    rig.to(T0 + HOUR - 20 * SECOND)
    now = rig.now_json()
    # the quarter hour closing at the top of the hour and the next one; the hour closing and the next hour (strike
    # nearest spot plus the bracket holding spot and both neighbours): 1 + 1 + 4 + 4
    assert now["feed"]["books_needed"] == 10 and now["feed"]["books_fresh"] == 10
    assert len(rig.feed.touches[-1][1]) == 10


def test_ten_cup_books_with_the_desks_eight_stay_under_2_s_on_the_real_feed(tmp_path):
    """The measured worst case through the real Feed: the desk's selected market and seven held markets (the most
    /live asks for) and the cup's ten legs. Over one read's 16 books, the cup's legs still ride every read."""
    from plugins.kalshi_desk import feed as feed_mod
    from urllib.parse import parse_qs, urlsplit
    clock = Clock(T0)
    desk = [f"KXBTCD-26DEC0310-T5{n}699.99" for n in range(8)]
    cup = [f"KXBTC15M-26DEC03{n:02d}-30" for n in range(10)]
    read_at = {}

    def answer(url, timeout):
        parts = urlsplit(url)
        names = parse_qs(parts.query)["tickers"]
        if parts.path.endswith("/markets/orderbooks"):
            for name in names:
                read_at.setdefault(name, []).append(clock())
            return json.dumps({"orderbooks": [{"ticker": name, "orderbook_fp": {
                "yes_dollars": [["0.4900", "100.00"]], "no_dollars": [["0.5000", "100.00"]]}} for name in names]})
        return json.dumps({"markets": [{"ticker": name, "yes_bid_dollars": "0.3000", "yes_ask_dollars": "0.3100",
                                        "no_bid_dollars": "0.6900", "no_ask_dollars": "0.7000"}
                                       for name in names[0].split(",")]})

    feed = feed_mod.Feed(http_get=answer, ws_connect=lambda url: None, clock=lambda: clock() / 1000,
                         sleeper=lambda seconds: False, thread_factory=lambda target, name: _Thread(target, name))
    adapter = runner_mod.FeedAdapter(feed)
    for second in range(12):
        feed.touch(desk[0], [], books=desk[1:])
        adapter.watch(cup, [])
        feed.read_quotes_once()
        feed.read_book_once()
        clock.now += SECOND - 1
        shot = adapter.read(cup, cup)
        for name in cup:
            row = shot["markets"][name]
            assert row["quote_source"] == "book" and shot["server_ms"] - row["quote_ts_ms"] < 2000, (second, name)
        clock.now += 1
    assert all(len(read_at[name]) == 12 for name in [desk[0], *cup]), "the selected market and every leg, every read"
    assert all(len(read_at[name]) >= 6 for name in desk[1:]), "the desk's other books share what is left"
    assert feed.live(desk[0], [])["feed"]["book"]["note"] == "18 books, each read every 2 s"


def test_a_cup_started_on_test_data_says_so_in_cup_json_now_json_and_on_every_event(tmp_path):
    rig = Rig(tmp_path)
    rig.feed.endpoints = {"test_data": True}
    cup = rig.start()
    rig.to(T0 + 3 * SECOND)
    assert cup["test_data"] is True and rig.now_json()["test_data"] is True
    events = rig.events()
    assert events and {event["test_data"] for event in events} == {True}
    assert {"window_open", "decision", "fill"} <= {event["kind"] for event in events}


def test_a_real_data_cup_pauses_in_plain_words_while_the_feed_reads_test_data_and_carries_on_after(tmp_path):
    rig = Rig(tmp_path)
    cup = rig.start()
    assert cup["test_data"] is False
    rig.to(T0 + 3 * SECOND)
    rig.feed.endpoints = {"test_data": True}
    rig.to(T0 + QUARTER + 5 * SECOND, step=5 * SECOND)
    text = ("paused: this contest started on Kalshi's real market and the feed now reads test data; no new windows or "
            "bets until it reads the real market again")
    now = rig.now_json()
    assert now["status"] == text
    assert [(problem["code"], problem["level"], problem["text"]) for problem in now["problems"]] == [
        ("test_data", "red", text)]
    logged, = [event for event in rig.events("problem") if event["code"] == "test_data"]
    assert (logged["text"], logged["test_data"]) == (text, False)
    assert [event["n"] for event in rig.events("window_open")] == [1], "no window admitted while the data differs"
    assert not [event for event in rig.events("decision") if event["ts_ms"] > T0 + 3 * SECOND]
    assert not [event for event in rig.events("window_open") if event.get("test_data") is not False]

    rig.feed.endpoints = {"test_data": False}
    rig.to(T0 + 2 * QUARTER + 5 * SECOND, step=5 * SECOND)
    assert rig.now_json()["status"] == "running"
    assert [(event["window"], event["n"]) for event in rig.events("window_open")] == [
        (m15_id(T0 + QUARTER), 1), (m15_id(T0 + 3 * QUARTER), 2)]


def test_a_test_data_cup_pauses_when_the_feed_reads_the_real_market(tmp_path):
    rig = Rig(tmp_path)
    rig.feed.endpoints = {"test_data": True}
    rig.start()
    rig.feed.endpoints = {"test_data": False}
    rig.to(T0 + 3 * SECOND)
    assert rig.now_json()["status"] == (
        "paused: this contest started on test data and the feed now reads Kalshi's real market; no new windows or "
        "bets until it reads test data again")
    assert rig.events("window_open") == []
