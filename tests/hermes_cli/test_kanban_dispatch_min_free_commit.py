"""Free-commit admission for kanban dispatch (``kanban.min_free_commit_gb``).

11/29 on Ilum: the dispatcher spawned by count only (8 total, 2 per profile)
while Windows commit sat at 840 MB and then 538 MB free, so agent load piled on
top of the GM's own apps; the system pagefile grew 22.0 -> 28.2 GB on C: and the
gates that need 20 GB refused to start (PR 292, PR 290).

This covers the fix: before the dispatcher claims a card it reads free commit
(``GlobalMemoryStatusEx`` ``ullAvailPageFile`` on Windows) and holds NEW workers
below ``kanban.min_free_commit_gb``. Unset means off (today's behavior); running
workers are never killed or paused; the hold logs once when it starts and once
when it lifts, and the held card carries the reason.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd

GIB = 1024 ** 3


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    """Isolated HERMES_HOME with an empty kanban DB.

    Binds the context-local home override as well as ``$HERMES_HOME``: ``get_hermes_home()``
    prefers the override, and an earlier test in a full-suite run can leave one bound, which
    otherwise points this file's config reads and DB writes at another home.
    """
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    token = set_hermes_home_override(home)
    try:
        kb.init_db()
        yield home
    finally:
        reset_hermes_home_override(token)


@pytest.fixture(autouse=True)
def _forget_hold_state():
    """Process state a test never inherits from another: the hold memory and the live-worker map.

    ``_live_worker_procs`` holds ``Popen`` handles parked by ``_default_spawn``; a test that spawned
    with a fake and left entries behind makes the next tick's ``reap_worker_zombies`` explode on
    ``proc.poll()``, which is a different test's mess, not this one's.
    """
    kbd._memory_hold_started_gb = None
    kbd._live_worker_procs.clear()
    yield
    kbd._memory_hold_started_gb = None
    kbd._live_worker_procs.clear()


def _gate(monkeypatch, *, need_gb, free_gb):
    """Pin the setting and the reading. ``free_gb=None`` = unreadable."""
    monkeypatch.setattr(kbd, "configured_min_free_commit_gb", lambda: need_gb)
    monkeypatch.setattr(
        kbd, "free_commit_bytes",
        lambda: None if free_gb is None else int(free_gb * GIB),
    )


def _spawn_recorder():
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    return spawns, fake_spawn


# ---------------------------------------------------------------------------
# The admission gate, through the dispatcher's real claim path
# ---------------------------------------------------------------------------

def test_below_threshold_claims_nothing(kanban_home, all_assignees_spawnable, monkeypatch):
    _gate(monkeypatch, need_gb=8.0, free_gb=3.1)
    spawns, fake_spawn = _spawn_recorder()

    with kbc.connect() as conn:
        ids = [kb.create_task(conn, title=t, assignee="alice") for t in ("a", "b")]
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        statuses = [kb.get_task(conn, tid).status for tid in ids]

    assert spawns == []
    assert res.spawned == []
    # Held, not dropped: the card stays ready for the next tick.
    assert statuses == ["ready", "ready"]
    assert res.memory_held == ids
    assert res.memory_hold is not None
    assert res.memory_hold.reason == "waiting for memory: 3.1 GB free, needs 8"


def test_above_threshold_claims_as_usual(kanban_home, all_assignees_spawnable, monkeypatch):
    _gate(monkeypatch, need_gb=8.0, free_gb=12.4)
    spawns, fake_spawn = _spawn_recorder()

    with kbc.connect() as conn:
        ids = [kb.create_task(conn, title=t, assignee="alice") for t in ("a", "b")]
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert sorted(spawns) == sorted(ids)
    assert len(res.spawned) == 2
    assert res.memory_hold is None
    assert res.memory_held == []


def test_unset_setting_claims_as_today(kanban_home, all_assignees_spawnable, monkeypatch):
    """NULL = off: a low reading must not hold anything on an unconfigured board."""
    _gate(monkeypatch, need_gb=None, free_gb=0.5)
    spawns, fake_spawn = _spawn_recorder()

    with kbc.connect() as conn:
        kb.create_task(conn, title="a", assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert len(spawns) == 1
    assert res.memory_hold is None


def test_unreadable_reading_fails_open(kanban_home, all_assignees_spawnable, monkeypatch):
    """A host that cannot report free commit must not stop dispatch."""
    _gate(monkeypatch, need_gb=8.0, free_gb=None)
    spawns, fake_spawn = _spawn_recorder()

    with kbc.connect() as conn:
        kb.create_task(conn, title="a", assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert len(spawns) == 1
    assert res.memory_hold is None


def test_hold_covers_the_review_lane_too(kanban_home, all_assignees_spawnable, monkeypatch):
    """A reviewer is a worker: the same admission applies before it is claimed."""
    _gate(monkeypatch, need_gb=8.0, free_gb=1.0)
    spawns, fake_spawn = _spawn_recorder()

    with kbc.connect() as conn:
        task = kb.create_task(conn, title="handoff", assignee="alice")
        assert kb.request_review(conn, task) is True
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        row = kb.get_task(conn, task)

    assert spawns == []
    assert row is not None and row.status == "review"
    assert res.memory_held == [task]


def test_running_workers_are_never_killed_or_paused(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """Admission stops NEW claims only — a running worker keeps its card."""
    _gate(monkeypatch, need_gb=8.0, free_gb=0.5)
    spawns, fake_spawn = _spawn_recorder()

    with kbc.connect() as conn:
        running = kb.create_task(conn, title="in flight", assignee="alice")
        assert kb.claim_task(conn, running) is not None
        waiting = kb.create_task(conn, title="next", assignee="bob")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        running_row = kb.get_task(conn, running)

    assert spawns == []
    assert running_row is not None and running_row.status == "running"
    assert res.memory_held == [waiting]


def test_hold_lifts_when_commit_recovers(kanban_home, all_assignees_spawnable, monkeypatch):
    """Held cards wait in ready and spawn on the first tick above the floor."""
    reading = {"free_gb": 3.1}
    monkeypatch.setattr(kbd, "configured_min_free_commit_gb", lambda: 8.0)
    monkeypatch.setattr(kbd, "free_commit_bytes", lambda: int(reading["free_gb"] * GIB))
    spawns, fake_spawn = _spawn_recorder()

    with kbc.connect() as conn:
        task = kb.create_task(conn, title="a", assignee="alice")
        kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        assert spawns == []
        reading["free_gb"] = 12.4
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert spawns == [task]
    assert res.memory_hold is None


# ---------------------------------------------------------------------------
# Board + log evidence
# ---------------------------------------------------------------------------

def test_held_card_shows_the_reason_once(kanban_home, all_assignees_spawnable, monkeypatch):
    """The card records why it waits — one event per hold, not one per tick."""
    _gate(monkeypatch, need_gb=8.0, free_gb=3.1)

    with kbc.connect() as conn:
        task = kb.create_task(conn, title="a", assignee="alice")
        kbd.dispatch_once(conn, spawn_fn=lambda *_a, **_k: 42)
        kbd.dispatch_once(conn, spawn_fn=lambda *_a, **_k: 42)
        events = [e for e in kb.list_events(conn, task) if e.kind == "memory_held"]

    assert len(events) == 1
    assert "waiting for memory: 3.1 GB free, needs 8" in str(events[0].payload)


def test_hold_and_lift_each_log_one_line(
    kanban_home, all_assignees_spawnable, monkeypatch, caplog,
):
    """Three held ticks and a lift: one start line, one lift line."""
    reading = {"free_gb": 2.0}
    monkeypatch.setattr(kbd, "configured_min_free_commit_gb", lambda: 8.0)
    monkeypatch.setattr(kbd, "free_commit_bytes", lambda: int(reading["free_gb"] * GIB))
    _spawns, fake_spawn = _spawn_recorder()

    with kbc.connect() as conn:
        kb.create_task(conn, title="a", assignee="alice")
        with caplog.at_level(logging.INFO, logger="hermes_cli.kanban_db"):
            kbd.dispatch_once(conn, spawn_fn=fake_spawn)
            kbd.dispatch_once(conn, spawn_fn=fake_spawn)
            kbd.dispatch_once(conn, spawn_fn=fake_spawn)
            reading["free_gb"] = 9.0
            kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    messages = [r.getMessage() for r in caplog.records]
    starts = [m for m in messages if "holding new workers" in m]
    lifts = [m for m in messages if "memory hold lifted" in m]
    assert len(starts) == 1, messages
    assert len(lifts) == 1, messages
    assert "2 GB free" in starts[0]
    assert "needs 8 GB" in starts[0]


def test_hold_is_not_a_stuck_dispatcher(kanban_home, all_assignees_spawnable, monkeypatch):
    """A deliberate memory hold must not advance the stuck warning."""
    _gate(monkeypatch, need_gb=8.0, free_gb=3.1)

    with kbc.connect() as conn:
        kb.create_task(conn, title="a", assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=lambda *_a, **_k: 42)

    assert kbd.tick_is_stuck(spawned=0, spawnable_uncapped=True, memory_hold=True) is False
    assert kbd.tick_is_stuck(spawned=0, spawnable_uncapped=True) is True
    assert res.memory_hold is not None
    assert "memory_hold=" in kbd.describe_suppression([res])


# ---------------------------------------------------------------------------
# The setting itself
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (8, 8.0),
        (7.5, 7.5),
        ("6", 6.0),
        (None, None),
        (0, None),
        (-2, None),
        ("lots", None),
        (True, None),
    ],
)
def test_configured_min_free_commit_gb(monkeypatch, raw, expected):
    # Patch by module PATH: another test can purge ``hermes_cli.*`` from ``sys.modules``, and the
    # reader imports the config module inside its body, so a patch applied to the module object this
    # file imported at collection time would miss it.
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {"kanban": {"min_free_commit_gb": raw}},
    )
    assert kbd.configured_min_free_commit_gb() == expected


def test_configured_min_free_commit_gb_absent_is_off(monkeypatch):
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {"kanban": {}})
    assert kbd.configured_min_free_commit_gb() is None


def test_configured_min_free_commit_gb_unreadable_config_is_off(monkeypatch):
    def boom():
        raise OSError("config.yaml unreadable")

    monkeypatch.setattr("hermes_cli.config.load_config_readonly", boom)
    assert kbd.configured_min_free_commit_gb() is None


@pytest.mark.skipif(
    not (sys.platform == "win32" or sys.platform.startswith("linux")),
    reason="free commit is readable on Windows and Linux only",
)
def test_free_commit_bytes_reads_the_real_host():
    """The platform reader is wired, not stubbed: a live positive reading."""
    from hermes_platform.host.facts import free_commit_bytes as platform_free_commit

    value = platform_free_commit()
    assert isinstance(value, int) and value > 0
    # And the dispatcher's seam reaches a live reader too (not a stub).
    seam = kbd.free_commit_bytes()
    assert isinstance(seam, int) and seam > 0
