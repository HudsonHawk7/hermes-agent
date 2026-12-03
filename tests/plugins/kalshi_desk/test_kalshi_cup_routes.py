"""The Cup routes: ``GET /cup``, ``/cup/now``, ``/cup/rules``, ``/cup/window``, ``/cup/strategy`` and the three
POSTs, served by ``plugin_api.py`` loaded by path the way Hermes mounts it.

The cup folder is a fixture built in tmp_path with the store the runner writes through; the routes are pointed at
it, and the runner the import hook makes is built on a thread that never starts. Nothing opens a socket.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from plugins.kalshi_desk.cup import board, rules as rules_mod
from plugins.kalshi_desk.cup.lock import OWNER_FILE, RunnerLock, cup_dir
from plugins.kalshi_desk.cup.store import CupStore
from plugins.kalshi_desk.cup.windows import window_id

API_FILE = Path(__file__).resolve().parents[3] / "plugins" / "kalshi_desk" / "dashboard" / "plugin_api.py"
PREFIX = "/api/plugins/kalshi_desk"
T0 = 1_796_256_000_000  # 2026-12-03T00:00:00Z
SECOND, MINUTE, QUARTER, HOUR = 1000, 60_000, 900_000, 3_600_000
GB = 1024 ** 3
PRIMARY_GROUP = ["gm-blackjack-a-early", "gm-blackjack-a-wait", "gm-blackjack-b-early", "gm-blackjack-b-wait"]
LUCK = ["gm-blackjack-flat-early", "gm-blackjack-flat-wait", "control-coinflip-ladder-a"]
DEFAULTS = rules_mod.load_default()
FIRST = window_id("m15", T0 + QUARTER)
SECOND_WINDOW = window_id("m15", T0 + 2 * QUARTER)
K1, K2 = "KXBTC15M-26DEC030015-15", "KXBTC15M-26DEC030030-30"
NET = 100_000 - 50_000 - 1750


class Threads:
    def __call__(self, target, name):
        class Never:
            def start(self):
                pass
        return Never()


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def _disk(path):
    return type("Usage", (), {"free": 10 * GB, "total": 100 * GB, "used": 90 * GB})()


@pytest.fixture
def api(monkeypatch, tmp_path):
    import agent.memory_provider
    monkeypatch.setattr(agent.memory_provider, "spawn_context_thread",
                        lambda target, name, daemon: Threads()(target, name))
    for name in [n for n in sys.modules if n.startswith("hermes_plugins_kalshi_desk_api")]:
        sys.modules.pop(name)
    spec = importlib.util.spec_from_file_location("kalshi_desk_cup_routes_under_test", API_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    clock = Clock(T0 + 20 * MINUTE)
    folder = cup_dir(tmp_path)
    monkeypatch.setattr(module, "cup_folder", lambda: folder)
    monkeypatch.setattr(module, "cup_default_root", lambda: tmp_path)
    monkeypatch.setattr(module, "cup_clock_ms", clock)
    monkeypatch.setattr(module, "cup_pid", lambda: 4242)
    app = FastAPI()
    app.include_router(module.router, prefix=PREFIX)
    return module, TestClient(app), folder, clock


def _store(folder, at):
    return CupStore(folder, 1, clock=lambda: at, disk_usage=_disk)


def _owner(folder, pid, heartbeat_ms, root):
    lock = RunnerLock(folder, clock=lambda: heartbeat_ms)
    assert lock.try_acquire()
    lock.write_owner(1, pid, root)
    lock.release()


def _now_body(ts_ms):
    return {"ts_ms": ts_ms, "epoch": 1, "pid": 4242, "status": "running", "paused": False, "scored": 1,
            "in_flight": 1, "closed": 1, "target": 100, "feed": {"quotes": None, "book": None, "spot": None},
            "problems": [{"code": "settle_late", "text": "late", "level": "amber", "since_ms": ts_ms}],
            "windows": []}


def _leg(ticker):
    return {"ticker": ticker, "role": "m15", "line": "60000", "cap": None}


def build(folder, root, clock):
    """One cup: window 1 traded by gm-blackjack-a-early (10 yes at 0.50, won), skipped by the flat luck control,
    closed and settled; window 2 open; the runner's owner file, its standings.json and a fresh now.json."""
    folder.mkdir(parents=True)
    CupStore(folder, None).write_control("start")
    store = _store(folder, T0 - 2 * MINUTE)
    store.start(DEFAULTS, "0.07", 100, T0 - 2 * MINUTE, "cup-engine-1", "abc1234",
                extra={"primary": "gm-blackjack-a-early", "primary_group": PRIMARY_GROUP, "control_seq": 1})
    decision = {"kind": "decision", "window": FIRST, "strategy": "gm-blackjack-a-early", "ticker": K1,
                "action": "buy", "side": "yes", "contracts": 10, "price": "0.5000", "why": "entry",
                "tick_ts_ms": T0, "ts_ms": T0, "state": {}, "unscored_own_windows": 0}
    events = [
        {"kind": "window_open", "window": FIRST, "family": "m15", "opens_ms": T0, "closes_ms": T0 + QUARTER, "n": 1,
         "legs": [_leg(K1)], "ts_ms": T0},
        decision,
        {"kind": "skip", "window": FIRST, "strategy": "gm-blackjack-flat-early", "reason": "thin book",
         "ladder_contracts": 10, "ts_ms": T0},
        {"kind": "fill", "window": FIRST, "strategy": "gm-blackjack-a-early", "ticker": K1, "action": "buy",
         "side": "yes", "contracts": 10, "price": "0.5000", "fee_cc": 1750, "why": "entry",
         "decision": f"{FIRST}|gm-blackjack-a-early|decision|0", "tick_ts_ms": T0 + SECOND, "ts_ms": T0 + SECOND},
        {"kind": "window_close", "window": FIRST, "ts_ms": T0 + QUARTER},
        {"kind": "window_open", "window": SECOND_WINDOW, "family": "m15", "opens_ms": T0 + QUARTER,
         "closes_ms": T0 + 2 * QUARTER, "n": 2, "legs": [_leg(K2)], "ts_ms": T0 + QUARTER},
        {"kind": "settle", "window": FIRST, "ticker": K1, "result": "yes", "expiration_value": "60100.5",
         "settled_ms": T0 + QUARTER + MINUTE, "ts_ms": T0 + QUARTER + MINUTE},
    ]
    stored = [store.append(event, n=0) for event in events]
    summary = {"id": FIRST, "family": "m15", "n": 1, "opens_ms": T0, "closes_ms": T0 + QUARTER, "legs": [_leg(K1)],
               "gap": False, "void": False}
    store.write_window(FIRST, summary)
    board.Board(folder, thread_factory=None, clock=lambda: clock() - 30 * SECOND).write_once(seq=1)
    _owner(folder, 4242, clock() - 2 * SECOND, root)
    (folder / "now.json").write_text(json.dumps(_now_body(clock() - SECOND)))
    return stored, summary


def _files(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*"))
            if path.is_file()}


def test_mounting_the_routes_makes_one_runner_on_the_default_roots_cup_folder(api):
    module, _client, _folder, _clock = api
    runner_mod = module._part("cup.runner")
    from hermes_constants import get_default_hermes_root
    made = runner_mod._PROCESS["runner"]
    assert isinstance(made, runner_mod.Runner) and runner_mod._PROCESS["thread"] is not None
    assert made.dir == cup_dir(get_default_hermes_root())
    assert not made.lock.held, "the thread was made but never started, so nothing took the lock"
    assert runner_mod.ensure_running() is made


# ---- GET /cup ---------------------------------------------------------------------------------------------------------

def test_cup_with_no_cup_says_not_started(api):
    _module, client, _folder, _clock = api
    response = client.get(PREFIX + "/cup")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "cup": {"status": "not started", "scored": 0, "target": 100, "in_flight": 0, "starts_at": None, "sha": None,
                "primary": None, "primary_group": [], "paused": False, "test_data": False, "about_hours": 20},
        "runner": {"state": "no runner", "owner_pid": None, "heartbeat_age_s": None, "problems": []},
        "void_rate_by_hour": [], "tables": {"combined": [], "m15": [], "hourly": []}, "ladder": [],
        "verdict": {"state": "not started", "text": "No cup has been started.", "leader": None, "primary": None},
        "verdicts": {}, "windows": [], "standings_as_of_window": None, "standings_ts_ms": None, "standings_ms": None,
        "standings_behind": False, "standings_note": None}


def test_cup_shows_the_counts_the_runner_the_tables_the_ladder_and_the_verdict(api, tmp_path):
    module, client, folder, clock = api
    build(folder, tmp_path, clock)

    body = client.get(PREFIX + "/cup").json()

    assert set(body) == {"cup", "runner", "void_rate_by_hour", "tables", "ladder", "verdict", "verdicts", "windows",
                         "standings_as_of_window", "standings_ts_ms", "standings_ms", "standings_behind",
                         "standings_note"}
    assert body["cup"] == {"status": "running", "scored": 1, "target": 100, "in_flight": 1,
                           "starts_at": T0 - 2 * MINUTE, "sha": rules_mod.rules_sha256(DEFAULTS),
                           "primary": "gm-blackjack-a-early", "primary_group": PRIMARY_GROUP, "paused": False,
                           "test_data": False, "about_hours": 20}
    written = board.read(folder)
    assert (body["standings_as_of_window"], body["standings_ts_ms"], body["standings_ms"], body["standings_behind"],
            body["standings_note"]) == (1, clock() - 30 * SECOND, written["standings_ms"], False, None)
    assert [(item["id"], item["n"], item["closed"], item["scored"]) for item in body["windows"]] == [
        (FIRST, 1, True, True), (SECOND_WINDOW, 2, False, False)]
    assert set(body["verdicts"]) == {"combined", "m15", "hourly"}
    assert body["runner"] == {"state": "running", "owner_pid": 4242, "heartbeat_age_s": 2.0,
                              "problems": [{"code": "settle_late", "text": "late", "level": "amber",
                                            "since_ms": clock() - SECOND}]}
    assert set(body["tables"]) == {"combined", "m15", "hourly"}
    assert {len(rows) for rows in body["tables"].values()} == {len(DEFAULTS)}
    m15 = {row["id"]: row for row in body["tables"]["m15"]}
    assert (m15["gm-blackjack-a-early"]["net_cc"], m15["gm-blackjack-a-early"]["says"]) == (
        NET, rules_mod.says(next(rule for rule in DEFAULTS if rule["id"] == "gm-blackjack-a-early")))
    assert m15["gm-blackjack-flat-early"]["skips_while_stake_high"] == 0

    ladder = {row["id"]: row for row in body["ladder"]}
    assert set(ladder) == {*PRIMARY_GROUP, *LUCK}
    assert {frozenset(row) for row in body["ladder"]} == {frozenset(
        {"id", "says", "control", *module.CUP_LADDER_COLUMNS, "m15_net_cc", "hourly_net_cc"})}
    assert (ladder["gm-blackjack-a-early"]["net_cc"], ladder["gm-blackjack-a-early"]["m15_net_cc"],
            ladder["gm-blackjack-a-early"]["stale_ladder_bets"]) == (NET, NET, 0)
    assert body["verdict"]["primary"] == "gm-blackjack-a-early"
    assert {"state", "text", "leader"} <= set(body["verdict"])


def test_cup_says_test_data_when_the_cup_was_started_on_test_data(api, tmp_path):
    _module, client, folder, _clock = api
    folder.mkdir(parents=True)
    _store(folder, T0).start(DEFAULTS, "0.07", 100, T0, "cup-engine-1", None,
                             extra={"primary": "gm-blackjack-a-early", "primary_group": PRIMARY_GROUP,
                                    "control_seq": 1, "test_data": True})
    assert client.get(PREFIX + "/cup").json()["cup"]["test_data"] is True


def test_cup_status_without_a_fresh_now_json_says_it_is_waiting_for_a_runner(api, tmp_path):
    _module, client, folder, clock = api
    build(folder, tmp_path, clock)
    clock.now += 20 * SECOND

    body = client.get(PREFIX + "/cup").json()
    assert body["cup"]["status"] == "waiting for a runner"
    assert body["runner"] == {"state": "no runner", "owner_pid": 4242, "heartbeat_age_s": 22.0, "problems": []}


def test_cup_names_the_owner_pid_when_another_process_runs_it(api, tmp_path):
    _module, client, folder, clock = api
    build(folder, tmp_path, clock)
    _owner(folder, 9999, clock() - SECOND, tmp_path)
    assert client.get(PREFIX + "/cup").json()["runner"]["state"] == "standby here, owner pid 9999"


def test_cup_never_works_out_standings_it_reads_the_runners_file(api, tmp_path, monkeypatch):
    module, client, folder, clock = api
    build(folder, tmp_path, clock)
    standings = module._part("cup.standings")

    def refused(*args, **kwargs):
        raise AssertionError("a route ran the standings")

    monkeypatch.setattr(standings, "standings", refused)
    monkeypatch.setattr(standings, "block_bootstrap", refused)
    _store(folder, T0 + 16 * MINUTE).append(
        {"kind": "skip", "window": SECOND_WINDOW, "strategy": "gm-blackjack-a-early", "reason": "stale",
         "ladder_contracts": 10, "ts_ms": T0 + 16 * MINUTE}, n=0)

    response = client.get(PREFIX + "/cup")
    assert response.status_code == 200, response.text
    assert response.json()["tables"] == board.read(folder)["tables"]
    (folder / "events.jsonl").write_bytes(b"{not an event}\n" * 3)
    assert client.get(PREFIX + "/cup").status_code == 200, "the event log is not read at all"


def test_standings_behind_the_runner_are_said_in_the_answer(api, tmp_path):
    _module, client, folder, clock = api
    build(folder, tmp_path, clock)
    now = _now_body(clock() - SECOND)

    (folder / "now.json").write_text(json.dumps(dict(now, closed=2)))
    body = client.get(PREFIX + "/cup").json()
    assert (body["standings_behind"], body["standings_as_of_window"], body["standings_note"]) == (
        True, 1, "Standings as of window 1; window 2 is being scored.")

    (folder / "now.json").write_text(json.dumps(dict(now, scored=2, closed=2)))
    body = client.get(PREFIX + "/cup").json()
    assert (body["cup"]["scored"], body["standings_behind"]) == (2, True), "the live count leads the standings"

    (folder / "now.json").write_text(json.dumps(now))
    assert client.get(PREFIX + "/cup").json()["standings_behind"] is False

    (folder / board.STANDINGS_FILE).unlink()
    body = client.get(PREFIX + "/cup").json()
    assert (body["standings_behind"], body["standings_as_of_window"], body["tables"]["combined"]) == (True, None, [])
    assert body["standings_note"] == "No standings yet: the contest runner works them out after each window."
    assert body["verdict"]["state"] == "waiting"

    clock.now += 20 * SECOND
    body = client.get(PREFIX + "/cup").json()
    assert (body["cup"]["status"], body["cup"]["scored"], body["standings_behind"]) == ("waiting for a runner", 0, True)


def test_a_half_written_standings_file_is_never_served(api, tmp_path):
    _module, client, folder, clock = api
    build(folder, tmp_path, clock)
    whole = (folder / board.STANDINGS_FILE).read_bytes()
    (folder / board.STANDINGS_FILE).write_bytes(whole[: len(whole) // 2])
    response = client.get(PREFIX + "/cup")
    assert response.status_code == 500
    assert response.json()["detail"].startswith("standings.json is not readable JSON (")


# ---- GET /cup/now -----------------------------------------------------------------------------------------------------

def test_cup_now_is_now_json_with_its_age_and_stale_past_10_s(api, tmp_path):
    _module, client, folder, clock = api
    before = client.get(PREFIX + "/cup/now")
    assert before.status_code == 200, "11: a contest not started yet is a normal state, not a 404"
    assert before.json() == {"status": "not started", "ts_ms": None, "age_ms": None, "stale": False, "paused": False,
                             "scored": 0, "in_flight": 0, "closed": 0, "target": 100, "feed": None, "problems": [],
                             "windows": []}
    assert client.get(PREFIX + "/cup").json()["cup"]["status"] == "not started"
    assert client.get(PREFIX + "/cup/rules").status_code == 200
    build(folder, tmp_path, clock)

    fresh = client.get(PREFIX + "/cup/now").json()
    assert fresh == dict(_now_body(clock() - SECOND), age_ms=1000, stale=False)
    clock.now += 9 * SECOND + 1
    assert client.get(PREFIX + "/cup/now").json() == dict(_now_body(T0 + 20 * MINUTE - SECOND), age_ms=10_001,
                                                          stale=True)


def test_a_started_contest_whose_runner_has_not_written_yet_says_so(api, tmp_path):
    _module, client, folder, clock = api
    build(folder, tmp_path, clock)
    (folder / "now.json").unlink()
    response = client.get(PREFIX + "/cup/now")
    assert (response.status_code, response.json()) == (404, {"detail": "The cup runner has not written what it is doing yet."})


def test_an_unreadable_now_json_is_a_sentence_not_a_trace(api, tmp_path):
    _module, client, folder, clock = api
    build(folder, tmp_path, clock)
    (folder / "now.json").write_text("{not json")
    response = client.get(PREFIX + "/cup/now")
    assert response.status_code == 500
    assert response.json()["detail"].startswith("now.json is not readable JSON (")


# ---- GET /cup/rules ---------------------------------------------------------------------------------------------------

SHORT = rules_mod.short_labels()


def test_cup_rules_lists_the_defaults_before_start_and_the_frozen_rules_after(api, tmp_path):
    _module, client, folder, clock = api
    before = client.get(PREFIX + "/cup/rules").json()
    expected = [{"id": rule["id"], "owner": rule["owner"], "control": rule["control"], "family": rule["family"],
                 "says": rules_mod.says(rule), "short": SHORT[rule["id"]], "rule": rule} for rule in DEFAULTS]
    assert before == {"frozen": False, "primary": "gm-blackjack-a-early", "primary_group": PRIMARY_GROUP,
                      "rules": expected}

    build(folder, tmp_path, clock)
    assert client.get(PREFIX + "/cup/rules").json() == {"frozen": True, "primary": "gm-blackjack-a-early",
                                                         "primary_group": PRIMARY_GROUP, "rules": expected}


# ---- GET /cup/window and /cup/strategy --------------------------------------------------------------------------------

def test_cup_window_gives_its_summary_and_its_events(api, tmp_path):
    _module, client, folder, clock = api
    stored, summary = build(folder, tmp_path, clock)

    body = client.get(PREFIX + "/cup/window", params={"id": FIRST}).json()
    assert body == {
        "summary": {"id": FIRST, "family": "m15", "n": 1, "opens_ms": T0, "closes_ms": T0 + QUARTER,
                    "legs": [_leg(K1)], "closed": True, "settles": {K1: "yes"}, "void": None,
                    "nets_cc": {"gm-blackjack-a-early": NET}, "file": summary},
        "events": [event for event in stored if event["window"] == FIRST]}

    missing = client.get(PREFIX + "/cup/window", params={"id": "m15:20261203T0115Z"})
    assert (missing.status_code, missing.json()) == (404, {"detail": "No window m15:20261203T0115Z in this cup."})


def test_cup_strategy_gives_the_rule_its_sentence_its_windows_and_its_ladder_path(api, tmp_path):
    _module, client, folder, clock = api
    build(folder, tmp_path, clock)
    rule = next(rule for rule in DEFAULTS if rule["id"] == "gm-blackjack-a-early")

    body = client.get(PREFIX + "/cup/strategy", params={"id": "gm-blackjack-a-early"}).json()
    line = {"window": FIRST, "family": "m15", "n": 1, "opens_ms": T0, "closes_ms": T0 + QUARTER, "void": None}
    assert body == {"id": "gm-blackjack-a-early", "says": rules_mod.says(rule), "rule": rule,
                    "windows": [dict(line, net_cc=NET, bet=10, result="won", skip_reason=None, next_bet=13,
                                     at_cap=False)],
                    "ladder_path": [10]}
    skipped = client.get(PREFIX + "/cup/strategy", params={"id": "gm-blackjack-flat-early"}).json()["windows"]
    assert skipped == [dict(line, net_cc=0, bet=None, result="did not trade", skip_reason="thin book", next_bet=10,
                            at_cap=False)]

    _store(folder, T0 + 16 * MINUTE).append(
        {"kind": "void", "window": SECOND_WINDOW, "strategy": None, "reason": "feed outage",
         "ts_ms": T0 + 16 * MINUTE}, n=0)
    voided = client.get(PREFIX + "/cup/strategy", params={"id": "gm-blackjack-a-early"}).json()["windows"]
    assert voided[1] == {"window": SECOND_WINDOW, "family": "m15", "n": 2, "opens_ms": T0 + QUARTER,
                         "closes_ms": T0 + 2 * QUARTER, "net_cc": None, "bet": None, "result": "void",
                         "void": "feed outage", "skip_reason": None, "next_bet": None, "at_cap": None}

    missing = client.get(PREFIX + "/cup/strategy", params={"id": "nobody"})
    assert (missing.status_code, missing.json()) == (404, {"detail": "No rule nobody in this cup."})


def test_window_and_strategy_say_no_cup_in_a_sentence(api):
    _module, client, _folder, _clock = api
    for path, ident in (("/cup/window", FIRST), ("/cup/strategy", "gm-blackjack-a-early")):
        response = client.get(PREFIX + path, params={"id": ident})
        assert (response.status_code, response.json()) == (404, {"detail": "No cup has been started."})


# ---- the POSTs --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("body", [None, {}, {"confirm": "true"}, {"confirm": 1}, {"confirm": False}])
def test_start_without_confirm_true_is_400_and_posts_nothing(api, body):
    _module, client, folder, _clock = api
    response = client.post(PREFIX + "/cup/start", json=body)
    assert (response.status_code, response.json()) == (
        400, {"detail": 'Starting a cup needs {"confirm": true}; nothing was posted.'})
    assert not folder.exists()


def test_start_from_another_hermes_root_is_refused(api, tmp_path):
    _module, client, folder, clock = api
    folder.mkdir(parents=True)
    _owner(folder, 9999, clock(), tmp_path / "elsewhere")
    response = client.post(PREFIX + "/cup/start", json={"confirm": True})
    assert response.status_code == 409
    assert response.json() == {"detail": f"This process's Hermes root is {tmp_path}, but the cup runner's is "
                                         f"{tmp_path / 'elsewhere'}; start the cup from the runner's Hermes."}
    assert not (folder / "control.jsonl").exists()


def test_start_is_refused_while_a_cup_is_here(api, tmp_path):
    _module, client, folder, clock = api
    build(folder, tmp_path, clock)
    cup_id = CupStore(folder, None).load_cup()["id"]
    before = _files(folder)
    response = client.post(PREFIX + "/cup/start", json={"confirm": True})
    assert (response.status_code, response.json()) == (
        409, {"detail": f"A cup is already here ({cup_id}); archive it before starting a new one."})
    assert _files(folder) == before


def test_the_posts_write_only_the_control_file(api, tmp_path):
    module, client, folder, clock = api
    response = client.post(PREFIX + "/cup/start", json={"confirm": True})
    assert response.status_code == 200, response.text
    assert set(response.json()["posted"]) == {"seq", "command", "ts_ms"}
    assert (response.json()["posted"]["seq"], response.json()["posted"]["command"]) == (1, "start")
    assert sorted(path.name for path in folder.iterdir()) == ["control.jsonl", "control.lock"]

    build_folder = cup_dir(tmp_path / "other")
    build(build_folder, tmp_path, clock)
    module.cup_folder = lambda: build_folder
    before = {name: data for name, data in _files(build_folder).items() if name != "control.jsonl"}
    assert client.post(PREFIX + "/cup/pause").json()["posted"]["command"] == "pause"
    assert client.get(PREFIX + "/cup").json()["cup"]["paused"] is True
    assert client.post(PREFIX + "/cup/resume").json()["posted"]["command"] == "resume"
    assert client.get(PREFIX + "/cup").json()["cup"]["paused"] is False
    after = _files(build_folder)
    assert {name: data for name, data in after.items() if name != "control.jsonl"} == before
    assert [json.loads(line)["command"] for line in after["control.jsonl"].splitlines()] == [
        "start", "pause", "resume"]
