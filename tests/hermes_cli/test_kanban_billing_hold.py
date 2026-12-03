"""A billing / credits wall parks the card; it is not respawned on the cooldown timer.

Measured (2026-11-29 19:23-19:45): with the Ollama Cloud session allowance at 0, every worker died
in ~70 s with rc 75 ("Billing or credits exhausted … deepseek-v4.1-flash:cloud") and the dispatcher
re-spawned the same cards about every minute, against the same wall, for as long as it lasted.

The contract: a rate-limited (rc 75) exit whose own reported output is a billing/credits wall parks
the card — ``blocked`` / ``capability`` — with the provider's words and its reset time when the
worker reported one. A plain throttle keeps today's spaced retry.

A gateway key's usage cap ("This API key reached its daily usage quota (8%). Resets in 12m.") is the
same wall (2026-11-30 20:48: ForceRoute's $50/day key; every seat crashed as "malformed" instead).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import psutil
import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd

NOW = int(time.time())
HOST = kb._claimer_id().split(":", 1)[0]
BILLING_OUTPUT = ("Billing or credits exhausted: HTTP 429 usage limit reached for "
                  "deepseek-v4.1-flash:cloud (session). Top up or wait for the reset.")
THROTTLE_OUTPUT = "HTTP 429 too many requests (rate limit), retry after 30s."
QUOTA_OUTPUTS = {
    "daily": "HTTP 400: This API key reached its daily usage quota (8%). Resets in 12m. "
             "Choose another allowed model after reset.",
    "weekly": "HTTP 400: This API key reached its weekly usage quota (100%). Resets in 3d. "
              "Choose another allowed model after reset.",
    "usd": "HTTP 400: This API key reached its daily USD usage quota ($50.00 of $50.00, 100%). "
           "Resets in 2h. Choose another allowed model after reset.",
}


def _absent_pid(base: int = 3_700_000) -> int:
    pid = base
    while psutil.pid_exists(pid):
        pid += 1
    return pid


@pytest.fixture
def board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_KANBAN_CRASH_GRACE_SECONDS", "0")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    # This suite itself runs inside a kanban worker, whose env names the LIVE board and whose
    # path is fenced read-only. Use an explicit temporary board so no test can touch it, ever.
    monkeypatch.delenv("HERMES_KANBAN_DB", raising=False)
    monkeypatch.delenv("HERMES_KANBAN_BOARD", raising=False)
    monkeypatch.setattr("agent.delegation_context.kanban_path_is_fenced", lambda path: False)
    db_path = tmp_path / "kanban.db"
    kb.init_db(db_path)
    conn = kbc.connect(db_path)
    yield _Board(conn)
    conn.close()


class _Board:
    def __init__(self, conn):
        self.conn = conn

    def dead_rate_limited_run(self, tid: str, *, output: str, resets_at=None, exit_code: int = 75) -> int:
        """A running card whose managed worker died with a quota exit and reported its output."""
        pid = _absent_pid()
        lock = f"{HOST}:{_absent_pid(base=3_920_000)}"
        started = NOW - 600
        run_id = int(self.conn.execute(
            "INSERT INTO task_runs (task_id, profile, status, claim_lock, claim_expires, "
            "worker_pid, started_at) VALUES (?, 'hera', 'running', ?, ?, ?, ?)",
            (tid, lock, NOW + 900, pid, started),
        ).lastrowid)
        self.conn.execute(
            "INSERT INTO tasks (id, title, assignee, status, created_at, claim_lock, claim_expires, "
            "worker_pid, worker_started_at, current_run_id, started_at, priority) "
            "VALUES (?, ?, 'hera', 'running', ?, ?, ?, ?, ?, ?, ?, 5)",
            (tid, tid, NOW - 86400, lock, NOW + 900, pid, started, run_id, started),
        )
        self.event(tid, run_id, "claimed", {"lock": lock}, started)
        self.event(tid, run_id, "spawned", {"pid": pid}, started)
        payload = {"pid": pid, "claim_lock": lock, "exit_code": exit_code, "last_output": output}
        if resets_at is not None:
            payload["resets_at"] = resets_at
        self.event(tid, run_id, "worker_result", payload, NOW - 30)
        self.conn.commit()
        return run_id

    def event(self, tid: str, run: int, kind: str, payload: dict, ts: int) -> None:
        self.conn.execute(
            "INSERT INTO task_events (task_id, run_id, kind, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?)", (tid, run, kind, json.dumps(payload), ts))

    def state(self, tid: str) -> dict:
        return dict(self.conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone())

    def run(self, run_id: int) -> dict:
        return dict(self.conn.execute("SELECT * FROM task_runs WHERE id = ?", (run_id,)).fetchone())


def test_billing_wall_parks_the_card_instead_of_respawning(board):
    run_id = board.dead_rate_limited_run("t_bill", output=BILLING_OUTPUT)
    board.conn.commit()
    kbd.detect_crashed_workers(board.conn)
    row = board.state("t_bill")
    assert row["status"] == "blocked"
    assert row["block_kind"] == "capability"
    assert row["claim_lock"] is None and row["worker_pid"] is None
    assert "billing wall" in row["last_failure_error"]
    assert "credits exhausted" in row["last_failure_error"]
    # The attempt is still an honest quota outcome, not a task failure.
    assert board.run(run_id)["outcome"] == "rate_limited"
    assert row["consecutive_failures"] == 0
    # And it is not offered back to the dispatcher as a rate-limited retry.
    assert "t_bill" not in (getattr(kbd.detect_crashed_workers, "_last_rate_limited", None) or [])


def test_billing_wall_reports_the_provider_reset_time(board):
    resets = NOW + 3600
    board.dead_rate_limited_run("t_reset", output=BILLING_OUTPUT, resets_at=resets)
    kbd.detect_crashed_workers(board.conn)
    reason = board.state("t_reset")["last_failure_error"]
    expected = time.strftime("%Y-%m-%d %H:%M %Z", time.localtime(resets))
    assert expected in reason
    assert "Held, not retried" in reason


def test_plain_throttle_still_takes_the_spaced_retry(board):
    board.dead_rate_limited_run("t_throttle", output=THROTTLE_OUTPUT)
    kbd.detect_crashed_workers(board.conn)
    row = board.state("t_throttle")
    assert row["status"] == "ready"
    assert row["block_kind"] is None
    assert "t_throttle" in (getattr(kbd.detect_crashed_workers, "_last_rate_limited", None) or [])


@pytest.mark.parametrize("output", QUOTA_OUTPUTS.values(), ids=QUOTA_OUTPUTS.keys())
def test_d_a_gateway_key_quota_wall_blocks_the_card_loud_instead_of_crashing(board, output):
    """No fallback left: the card is blocked ``capability`` with the provider's words, not respawned."""
    run_id = board.dead_rate_limited_run("t_quota", output=output)
    kbd.detect_crashed_workers(board.conn)
    row = board.state("t_quota")
    assert row["status"] == "blocked"
    assert row["block_kind"] == "capability"
    assert row["claim_lock"] is None and row["worker_pid"] is None
    assert "usage quota" in row["last_failure_error"]
    assert "Resets in" in row["last_failure_error"]  # the provider's own words, reset time included
    assert "Not retried on a timer" in row["last_failure_error"]
    assert board.run(run_id)["outcome"] == "rate_limited"  # an honest quota outcome, not a task failure
    assert row["consecutive_failures"] == 0
    assert "t_quota" not in (getattr(kbd.detect_crashed_workers, "_last_rate_limited", None) or [])


def test_d_the_quota_wall_names_the_moment_the_key_works_again(board):
    resets = NOW + 12 * 60
    board.dead_rate_limited_run("t_quota_reset", output=QUOTA_OUTPUTS["daily"], resets_at=resets)
    kbd.detect_crashed_workers(board.conn)
    reason = board.state("t_quota_reset")["last_failure_error"]
    assert time.strftime("%Y-%m-%d %H:%M %Z", time.localtime(resets)) in reason


def test_d_a_400_that_only_mentions_a_quota_parameter_is_not_parked_as_a_wall(board):
    board.dead_rate_limited_run("t_param", output="HTTP 400: the quota parameter is not valid here; retry after 30s.")
    kbd.detect_crashed_workers(board.conn)
    assert board.state("t_param")["status"] == "ready"
