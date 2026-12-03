"""``hermes jump`` core: prepare, switch, back, adopt, plans and the helper, against a fake io.

Every branch here runs the real protocol code; only the side effects are faked. The real junction, git and
lock are exercised in test_jump_io.py and test_jump_sandbox.py.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pytest

from hermes_cli import force_live_update as flu
from hermes_cli import jump
from hermes_cli import jump_io
from hermes_cli.subcommands.jump import build_jump_parser
from tests.hermes_cli.jump_support import (
    assert_contract,
    NOW, SHA_A, SHA_B, SHA_C, FakeIO, fake_layout, mark_prepared,
)


def parse(*argv: str) -> argparse.Namespace:
    root = argparse.ArgumentParser()
    build_jump_parser(root.add_subparsers(dest="command"), cmd_jump=lambda a: 0)
    return root.parse_args(["jump", *argv])


def core(io: FakeIO) -> list[str]:
    return [n for n in io.names() if ":" not in n]


@pytest.fixture
def layout(tmp_path):
    return fake_layout(tmp_path)


@pytest.fixture
def io(layout):
    return FakeIO(layout)


# --- prepare -------------------------------------------------------------------------------


def test_prepare_touches_only_the_inactive_slot(layout, io):
    outcome = jump.run_prepare(io, layout)
    assert outcome.exit_code == jump.EXIT_OK, outcome
    assert io.slots_touched() == {"B"}
    forbidden = {"pause", "resume", "stop_gateway", "start_gateway", "repoint", "swap_desktop_plugins",
                 "write_restart_pending"}
    assert not forbidden & set(io.names())
    state = jump.load_state(layout)
    assert state["active"] == "A"
    assert state["slots"]["B"]["sha"] == SHA_B and state["slots"]["B"]["ready"] is True
    assert set(state["slots"]["B"]["checks"]) == set(jump.CHECK_NAMES)
    assert state["slots"]["A"]["sha"] == SHA_A
    assert core(io)[0] == "lock" and core(io)[-1] == "unlock"


def test_prepare_with_to_builds_that_sha_and_skip_desktop_skips_the_pack(layout, io):
    outcome = jump.run_prepare(io, layout, to=SHA_C, skip_desktop=True)
    assert outcome.exit_code == jump.EXIT_OK
    assert "install_desktop" not in io.names()
    assert ("checkout", "B", SHA_C) in io.calls
    state = jump.load_state(layout)
    assert state["slots"]["B"]["sha"] == SHA_C
    assert state["slots"]["B"]["desktop"] == {"packed": False, "skipped": True, "plugins_staged": True}


def test_prepare_in_slot_b_active_builds_slot_a(tmp_path):
    layout = fake_layout(tmp_path, active="B")
    io = FakeIO(layout, active="B")
    assert jump.run_prepare(io, layout).exit_code == jump.EXIT_OK
    assert io.slots_touched() == {"A"}


def test_second_prepare_refuses_while_the_lock_is_held(layout, io):
    io.busy = True
    outcome = jump.run_prepare(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED
    assert "another update holds the lock" in outcome.summary
    assert io.slots_touched() == set()
    assert jump.load_state(layout)["slots"]["B"]["sha"] is None


@pytest.mark.parametrize("step", ["install_python", "complete_source", "install_desktop", "stage_desktop_plugins"])
def test_a_failed_prepare_step_leaves_the_slot_not_ready(layout, io, step):
    io.fail[step] = flu.StepResult(False, f"{step} broke")
    outcome = jump.run_prepare(io, layout)
    assert outcome.exit_code == jump.EXIT_FAILED
    record = jump.load_state(layout)["slots"]["B"]
    assert record["ready"] is False and f"{step} broke" in record["error"]
    refused = jump.run_switch(io, layout)
    assert refused.exit_code == jump.EXIT_REFUSED and "not prepared" in refused.summary


def test_a_failed_check_is_recorded_and_blocks_switch(layout, io):
    io.fail["run_check:plugins"] = flu.StepResult(False, "plugin x refused")
    outcome = jump.run_prepare(io, layout)
    assert outcome.exit_code == jump.EXIT_FAILED and "plugins" in outcome.summary
    checks = jump.load_state(layout)["slots"]["B"]["checks"]
    assert checks["plugins"] == {"ok": False, "detail": "plugin x refused"}
    assert checks["version"]["ok"] and checks["gateway_import"]["ok"]
    assert "(failed: plugins)" in jump.run_switch(io, layout).summary


def test_prepare_refuses_while_desktop_still_runs_the_slot_it_would_rebuild(layout, io):
    jump.atomic_write_json(layout.restart_pending_path, {"slot": "B", "sha": SHA_B, "kind": "switch"})
    io.desktop_up = True
    outcome = jump.run_prepare(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED
    assert "Desktop is still running" in outcome.summary and "restart" in outcome.summary
    assert io.slots_touched() == set() and "ensure_slot" not in io.names()
    assert layout.restart_pending_path.is_file(), "the marker stays while Desktop still runs the old slot"
    assert jump.load_state(layout)["slots"]["B"].get("state") != "preparing", "refused before it touched anything"


def test_prepare_clears_a_stale_restart_marker_when_no_desktop_runs(layout, io):
    jump.atomic_write_json(layout.restart_pending_path, {"slot": "B", "sha": SHA_B, "kind": "switch"})
    io.desktop_up = False
    outcome = jump.run_prepare(io, layout)
    assert outcome.exit_code == jump.EXIT_OK, outcome.summary
    assert not layout.restart_pending_path.exists() and "stale" in " ".join(outcome.notes)


def test_prepare_exception_is_recorded_not_raised(layout, io):
    io.fail["fetch"] = jump.JumpRefused("git fetch origin force/carry failed: offline")
    outcome = jump.run_prepare(io, layout)
    assert outcome.exit_code == jump.EXIT_FAILED and "offline" in outcome.summary
    assert jump.load_state(layout)["slots"]["B"]["ready"] is False


def test_prepare_repairs_the_active_slot_mirror_from_the_junction_and_state(layout, io):
    # ACTIVE_SLOT is a mirror of state.json, not a third opinion: a stale one (a kill, a hand edit) is
    # repaired from what the junction points at instead of refusing every command forever.
    jump.write_active_file(layout, "B")
    outcome = jump.run_prepare(io, layout)
    assert outcome.exit_code == jump.EXIT_OK, outcome
    assert jump.read_active_file(layout) == "A"
    assert jump.load_state(layout)["active"] == "A"


def test_prepare_refuses_when_the_junction_points_outside_the_slots(layout, io):
    io.link = None
    assert "missing or not a junction" in jump.run_prepare(io, layout).summary


def test_prepare_marks_the_slot_preparing_so_back_cannot_use_it_mid_build(layout, io):
    seen = {}
    original = io.checkout

    def spy(slot, sha):
        seen.update(jump.load_state(layout)["slots"][slot])
        original(slot, sha)

    io.checkout = spy
    jump.run_prepare(io, layout)
    assert seen["state"] == "preparing" and seen["sha"] is None and seen["ready"] is False


# --- switch --------------------------------------------------------------------------------


def prepared(layout, io, sha=SHA_B):
    io.heads["B"] = sha
    mark_prepared(layout, "B", sha)


def test_switch_runs_the_steps_in_order_and_records_everything(layout, io):
    prepared(layout, io)
    outcome = jump.run_switch(io, layout, by="tester")
    assert outcome.exit_code == jump.EXIT_OK, outcome
    assert core(io) == [
        "lock", "pause", "running_cards", "live_sessions", "run_check", "stop_gateway", "repoint", "swap_desktop_plugins",
        "start_gateway", "prove_gateway", "write_restart_pending", "resume", "unlock",
    ]
    assert ("run_check", "B", "version") in io.calls
    assert ("repoint", "B") in io.calls and ("prove_gateway", 100, SHA_B) in io.calls
    state = jump.load_state(layout)
    assert state["active"] == "B" and jump.read_active_file(layout) == "B"
    assert state["slots"]["A"]["last_ran_sha"] == SHA_A
    entry = state["history"][-1]
    assert (entry["kind"], entry["from_slot"], entry["to_slot"], entry["by"]) == ("switch", "A", "B", "tester")
    assert (entry["from_sha"], entry["to_sha"]) == (SHA_A, SHA_B) and entry["at"]
    pending = json.loads(layout.restart_pending_path.read_text(encoding="utf-8"))
    assert pending["slot"] == "B" and pending["sha"] == SHA_B
    log = [json.loads(x) for x in layout.publish_log_path.read_text(encoding="utf-8").splitlines()]
    assert log[-1]["outcome"] == "switched" and log[-1]["slot"] == "B" and log[-1]["previous"] == "A"
    assert not any(name in io.names() for name in ("relaunch_desktop", "clear_restart_pending"))


def test_the_desktop_pid_is_waited_on_after_every_precheck_and_accepted_comes_between(layout, io):
    prepared(layout, io)
    io.accepted = lambda: io.calls.append(("ACCEPTED",))
    outcome = jump.run_switch(io, layout, relaunch_desktop=True, desktop_pid=4242, desktop_wait=30,
                              accepted=io.accepted)
    assert outcome.exit_code == jump.EXIT_OK, outcome
    assert core(io) == [
        "lock", "pause", "running_cards", "live_sessions", "run_check", "ACCEPTED", "wait_for_pid_exit", "stop_gateway", "repoint",
        "swap_desktop_plugins", "start_gateway", "prove_gateway", "write_restart_pending", "resume",
        "relaunch_desktop", "clear_restart_pending", "unlock",
    ]
    assert ("wait_for_pid_exit", 4242, 30) in io.calls


@pytest.mark.parametrize(
    "setup, message",
    [
        (lambda io, layout: None, "holds no prepared version"),
        (lambda io, layout: setattr(io, "cards", [flu.RunningCard("default", "t_1", "card one")]), "pass --now"),
        (lambda io, layout: io.fail.update({"run_check:version": flu.StepResult(False, "version FAILED")}), "smoke test"),
    ],
)
def test_a_refusal_never_prints_accepted_and_never_waits_for_desktop(layout, io, setup, message):
    if message != "holds no prepared version":
        prepared(layout, io)
    setup(io, layout)
    lines = []
    outcome = jump.run_switch(io, layout, relaunch_desktop=True, desktop_pid=4242, accepted=lambda: lines.append("ACCEPTED"))
    assert outcome.exit_code == jump.EXIT_REFUSED and message in outcome.summary
    assert lines == [] and "wait_for_pid_exit" not in io.names()


def test_desktop_that_never_closes_releases_the_quiet_window_and_the_lock_and_changes_nothing(layout, io):
    prepared(layout, io)
    before = jump.load_state(layout)
    io.desktop_exits = False
    outcome = jump.run_switch(io, layout, relaunch_desktop=True, desktop_pid=4242, desktop_wait=12.5,
                              accepted=lambda: None)
    assert outcome.exit_code == jump.EXIT_REFUSED
    assert outcome.summary == "jump switch refused: Desktop did not close within 12.5 s"
    assert core(io)[-2:] == ["resume", "unlock"], "the quiet window and the lock are both released"
    assert not {"stop_gateway", "repoint", "swap_desktop_plugins", "write_restart_pending",
                "relaunch_desktop"} & set(io.names())
    assert jump.load_state(layout) == before and jump.read_active_file(layout) == "A"
    last = json.loads(layout.publish_log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert last["outcome"] == "desktop-wait-timeout"


def test_the_desktop_flags_reach_the_helper_and_are_validated(layout, io, capsys):
    seen = []
    code = jump.main(parse("switch", "--apply", "--relaunch-desktop", "--desktop-pid", "77",
                           "--desktop-wait-timeout", "9"), layout=layout, io=io,
                     spawn=lambda a, e, d: seen.append(a) or 0)
    assert code == 0 and seen[0][-4:] == ["--desktop-pid", "77", "--desktop-wait-timeout", "9.0"]
    for argv, why in (
        (("--desktop-pid", "77"), "together with --relaunch-desktop"),
        (("--relaunch-desktop", "--desktop-pid", "77", "--detach"), "cannot run with --detach"),
        (("--relaunch-desktop", "--desktop-pid", "0"), "positive process id"),
        (("--relaunch-desktop", "--desktop-pid", "5", "--desktop-wait-timeout", "0"), "greater than zero"),
    ):
        assert jump.main(parse("back", "--apply", *argv), layout=layout, io=io, spawn=lambda *a: 0) == jump.EXIT_REFUSED
        assert why in capsys.readouterr().err


def test_a_helper_refusal_ends_with_a_refused_line_on_stderr(layout, io, capsys, monkeypatch):
    monkeypatch.setattr(jump, "RealJumpIO", None, raising=False)
    from hermes_cli import jump_io

    monkeypatch.setattr(jump_io, "RealJumpIO", lambda layout_: io)
    monkeypatch.setenv("HERMES_HOME", str(layout.home))
    assert jump.helper_main(["switch", "--by", "t"]) == jump.EXIT_REFUSED
    captured = capsys.readouterr()
    assert captured.err.strip() == "REFUSED: slot B holds no prepared version"


def test_the_helper_prints_accepted_once_before_it_waits_and_only_with_relaunch_desktop(layout, io, capsys, monkeypatch):
    prepared(layout, io)
    from hermes_cli import jump_io

    monkeypatch.setattr(jump_io, "RealJumpIO", lambda layout_: io)
    monkeypatch.setenv("HERMES_HOME", str(layout.home))
    seen = []
    original = io.wait_for_pid_exit
    io.wait_for_pid_exit = lambda pid, seconds: seen.append(capsys.readouterr().out) or original(pid, seconds)
    assert jump.helper_main(["switch", "--relaunch-desktop", "--desktop-pid", "9"]) == jump.EXIT_OK
    assert seen[0].splitlines()[-1] == "ACCEPTED" and seen[0].count("ACCEPTED") == 1


def test_switch_refuses_an_unprepared_slot_and_changes_nothing(layout, io):
    outcome = jump.run_switch(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED and "holds no prepared version" in outcome.summary
    assert not {"pause", "stop_gateway", "repoint"} & set(io.names())


def test_switch_refuses_when_the_slot_on_disk_is_not_what_state_recorded(layout, io):
    prepared(layout, io)
    io.heads["B"] = SHA_C
    outcome = jump.run_switch(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED and "state recorded" in outcome.summary


def test_switch_refuses_when_both_slots_hold_the_same_version(layout, io):
    prepared(layout, io, sha=SHA_A)
    assert "nothing to switch to" in jump.run_switch(io, layout).summary


def test_running_cards_refuse_the_switch_unless_now_and_the_pause_is_lifted(layout, io):
    prepared(layout, io)
    io.cards = [flu.RunningCard("default", "t_1", "card one")]
    refused = jump.run_switch(io, layout)
    assert refused.exit_code == jump.EXIT_REFUSED and "pass --now" in refused.summary
    assert "stop_gateway" not in io.names() and core(io)[-2:] == ["resume", "unlock"]
    io.calls.clear()
    forced = jump.run_switch(io, layout, now=True)
    assert forced.exit_code == jump.EXIT_OK and "overridden by --now" in " ".join(forced.notes)


def test_live_gateway_sessions_refuse_the_switch_before_accepted_unless_now(layout, io):
    """A chat turn, cron job or delegation the gateway is running is not a card: the switch must still see it
    and refuse before Desktop is told to close (12/3: a restart cut an architect turn 70 min in)."""
    prepared(layout, io)
    io.live = ["chat turn agent:architect:local:dm:x, running 4200s", "cron job 1d40753a57e0, running 1188s"]
    lines = []
    refused = jump.run_switch(io, layout, relaunch_desktop=True, desktop_pid=7, accepted=lambda: lines.append("ACCEPTED"))
    assert refused.exit_code == jump.EXIT_REFUSED
    assert "2 live gateway session(s) would be interrupted" in refused.summary and "pass --now" in refused.summary
    assert "chat turn agent:architect:local:dm:x" in refused.summary and "cron job 1d40753a57e0" in refused.summary
    assert lines == [] and not {"wait_for_pid_exit", "stop_gateway", "repoint", "relaunch_desktop"} & set(io.names())
    assert core(io)[-2:] == ["resume", "unlock"]
    io.calls.clear()
    forced = jump.run_switch(io, layout, now=True)
    assert forced.exit_code == jump.EXIT_OK, forced
    assert ("stop_gateway", True) in io.calls, "--now is the only way the stop interrupts live work"
    assert "2 live gateway session(s) interrupted by --now" in forced.notes


def test_without_now_the_stop_never_asks_to_interrupt(layout, io):
    prepared(layout, io)
    assert jump.run_switch(io, layout).exit_code == jump.EXIT_OK
    assert ("stop_gateway", False) in io.calls and ("stop_gateway", True) not in io.calls


def test_a_stop_the_gateway_refuses_after_desktop_closed_changes_nothing_and_brings_desktop_back(layout, io):
    """Work went live during the Desktop wait: the gateway's guard keeps it up. Nothing has changed, so there
    is nothing to roll back (a rollback would restart the gateway and cut that work) and Desktop comes back."""
    prepared(layout, io)
    before = jump.load_state(layout)
    io.stop_refuses = True
    outcome = jump.run_switch(io, layout, relaunch_desktop=True, desktop_pid=7, accepted=lambda: None)
    assert outcome.exit_code == jump.EXIT_REFUSED, outcome
    assert outcome.summary.startswith("jump switch refused: the gateway would not stop, nothing was changed")
    assert "1 live session(s) would be interrupted" in outcome.summary
    assert not {"repoint", "swap_desktop_plugins", "start_gateway", "prove_gateway", "write_restart_pending"} & set(io.names())
    assert io.gateway_up and io.pid == 100, "the running gateway was never touched"
    assert ("relaunch_desktop", "A") in io.calls and io.calls.index(("relaunch_desktop", "A")) > io.names().index("resume")
    state = jump.load_state(layout)
    assert state["active"] == "A" and state["history"] == before["history"] and jump.read_active_file(layout) == "A"
    assert "the gateway would not stop" in state["last_failure"]["error"]
    last = json.loads(layout.publish_log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert last["outcome"] == "stop-refused"


def test_a_failed_pause_refuses_before_touching_anything(layout, io):
    prepared(layout, io)
    io.fail["pause"] = flu.StepResult(False, "hermes pause failed (boom)")
    outcome = jump.run_switch(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED
    assert not {"stop_gateway", "repoint", "resume"} & set(io.names())


def test_a_successful_switch_records_outcome_ok_in_the_history(layout, io):
    prepared(layout, io)
    assert jump.run_switch(io, layout, by="t").exit_code == jump.EXIT_OK
    assert jump.load_state(layout)["history"][-1]["outcome"] == "ok"


class Killed(BaseException):
    """The process dying between two steps: nothing after it runs, and no rollback gets a chance."""


def read_state(layout):
    return json.loads(layout.state_path.read_text(encoding="utf-8"))


def test_a_kill_between_the_link_swap_and_the_state_write_is_repaired_on_the_next_run(layout, io, monkeypatch):
    # 12/3: a kill in the window between `mklink /J` and state.json left the link on B and the record on A,
    # and the next command refused forever ("refusing until they agree"). The junction is the truth: it is a
    # single directory entry, so a crash cannot leave it half written. The next run records what it says.
    prepared(layout, io)
    real_save = jump.save_state
    monkeypatch.setattr(jump, "save_state", lambda *a, **k: (_ for _ in ()).throw(Killed()))
    with pytest.raises(Killed):
        jump.run_switch(io, layout, by="t")
    monkeypatch.setattr(jump, "save_state", real_save)

    assert io.link == "B", "the link moved before the process died"
    assert read_state(layout)["active"] == "A" and jump.read_active_file(layout) == "A", "the crash residue"
    assert layout.pending_switch_path.is_file(), "the intent was journalled before the link moved"

    state = jump.load_state(layout)
    assert jump.require_agreement(io, layout, state) == "B"
    assert read_state(layout)["active"] == "B" and jump.read_active_file(layout) == "B"
    assert not layout.pending_switch_path.exists(), "the journal is spent once it has been honoured"
    log = [json.loads(x) for x in layout.publish_log_path.read_text(encoding="utf-8").splitlines()]
    assert log[-1]["outcome"] == "recovered" and log[-1]["slot"] == "B"
    assert jump.status_report(layout, io)["last_recovery"]["slot"] == "B"


def test_a_kill_after_the_state_write_but_before_its_mirror_is_repaired_on_the_next_run(layout, io, monkeypatch):
    prepared(layout, io)
    real_write = jump.write_active_file
    monkeypatch.setattr(jump, "write_active_file", lambda *a, **k: (_ for _ in ()).throw(Killed()))
    with pytest.raises(Killed):
        jump.run_switch(io, layout, by="t")
    monkeypatch.setattr(jump, "write_active_file", real_write)

    assert read_state(layout)["active"] == "B", "state.json is the record and it moved"
    assert jump.read_active_file(layout) == "A", "ACTIVE_SLOT is only the mirror of state.json"

    state = jump.load_state(layout)
    assert jump.require_agreement(io, layout, state) == "B"
    assert jump.read_active_file(layout) == "B"


def test_a_kill_before_the_link_swap_keeps_the_old_slot_and_drops_the_journal(layout, io):
    prepared(layout, io)
    io.fail["repoint"] = Killed()
    with pytest.raises(Killed):
        jump.run_switch(io, layout, by="t")

    assert io.link == "A", "the link never moved"
    assert layout.pending_switch_path.is_file(), "the intent was written before the link moved"

    state = jump.load_state(layout)
    assert jump.require_agreement(io, layout, state) == "A"
    assert read_state(layout)["active"] == "A" and jump.read_active_file(layout) == "A"
    assert not layout.pending_switch_path.exists()


def test_a_journal_that_disagrees_with_the_link_on_both_ends_refuses_rather_than_guessing(layout, io):
    prepared(layout, io)
    jump.atomic_write_json(layout.pending_switch_path, {"active": "A", "target": "B", "from_sha": SHA_A,
                                                        "to_sha": SHA_B, "kind": "switch", "by": "t", "at": "t"})
    io.link = None  # neither slot: the junction is missing
    state = jump.load_state(layout)
    with pytest.raises(jump.JumpRefused, match="missing or not a junction"):
        jump.require_agreement(io, layout, state)


def test_the_switch_clears_its_journal_on_success_and_after_a_clean_rollback(layout, io):
    prepared(layout, io)
    assert jump.run_switch(io, layout, by="t").exit_code == jump.EXIT_OK
    assert not layout.pending_switch_path.exists()

    io.fail["swap_desktop_plugins"] = RuntimeError("forced")
    outcome = jump.run_switch(io, layout, by="t")
    assert outcome.exit_code == jump.EXIT_ROLLED_BACK, outcome
    assert not layout.pending_switch_path.exists(), "a clean rollback leaves nothing to recover"


def test_a_state_write_lands_atomically_through_a_temp_file_in_the_slots_root(layout, io):
    prepared(layout, io)
    written = []
    real_replace = jump.os.replace

    def watch(src, dst):
        written.append((str(src), str(dst)))
        return real_replace(src, dst)

    jump.os.replace = watch
    try:
        assert jump.run_switch(io, layout, by="t").exit_code == jump.EXIT_OK
    finally:
        jump.os.replace = real_replace
    targets = [dst for _, dst in written]
    assert str(layout.state_path) in targets and str(layout.active_slot_file) in targets
    assert all(Path(src).parent == layout.slots_root for src, dst in written
               if dst in (str(layout.state_path), str(layout.active_slot_file)))


def test_a_rollback_that_fails_is_its_own_outcome_with_the_manual_recovery_line(layout, io):
    prepared(layout, io)
    cause = flu.StepResult(False, "forced")
    io.fail["start_gateway"] = [cause, flu.StepResult(False, "old gateway would not start")]
    io.fail["repoint"] = [None, OSError("junction busy")]
    outcome = jump.run_switch(io, layout)
    assert outcome.exit_code == jump.EXIT_ROLLBACK_FAILED and not outcome.rolled_back
    assert "rollback FAILED" in outcome.summary and "rolled back" not in outcome.summary
    assert "junction" in outcome.summary and "start old gateway" in outcome.summary
    assert "Manual recovery" in outcome.summary and "hermes-agent" in outcome.summary
    state = jump.load_state(layout)
    assert state["history"][-1]["outcome"] == "rollback_failed" and state["last_failure"]["error"]
    last = json.loads(layout.publish_log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert last["outcome"] == "rollback-failed"
    assert core(io)[-2:] == ["resume", "unlock"]


@pytest.mark.parametrize("scenario", ["ok", "rolled_back", "rollback_failed"])
def test_every_outcome_after_desktop_closed_relaunches_it_from_the_slot_active_at_the_end(layout, io, scenario):
    prepared(layout, io)
    if scenario == "rolled_back":
        io.fail["start_gateway"] = [flu.StepResult(False, "forced")]
    if scenario == "rollback_failed":
        io.fail["start_gateway"] = [flu.StepResult(False, "forced"), flu.StepResult(False, "still down")]
        io.fail["repoint"] = [None, OSError("junction busy")]
    outcome = jump.run_switch(io, layout, relaunch_desktop=True, desktop_pid=7, accepted=lambda: None)
    expected_slot = {"ok": "B", "rolled_back": "A", "rollback_failed": "B"}[scenario]
    assert ("relaunch_desktop", expected_slot) in io.calls, (scenario, outcome.summary, io.calls)
    assert io.calls.index(("relaunch_desktop", expected_slot)) > io.names().index("resume")
    assert core(io)[-1] == "unlock" or core(io)[-2:] == ["clear_restart_pending", "unlock"] or "relaunch_desktop" in core(io)


@pytest.mark.parametrize("fault", ["cards", "timeout"])
def test_a_refusal_leaves_desktop_open_so_nothing_is_relaunched(layout, io, fault):
    prepared(layout, io)
    if fault == "cards":
        io.cards = [flu.RunningCard("default", "t_1", "card one")]
    else:
        io.desktop_exits = False
    outcome = jump.run_switch(io, layout, relaunch_desktop=True, desktop_pid=7, accepted=lambda: None)
    assert outcome.exit_code == jump.EXIT_REFUSED and "relaunch_desktop" not in io.names()


def test_a_failed_smoke_test_refuses_with_the_live_slot_unchanged(layout, io):
    prepared(layout, io)
    io.fail["run_check:version"] = flu.StepResult(False, "version FAILED")
    outcome = jump.run_switch(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED and "smoke test of slot B failed" in outcome.summary
    assert not {"stop_gateway", "repoint"} & set(io.names())
    assert core(io)[-2:] == ["resume", "unlock"]
    assert jump.load_state(layout)["active"] == "A"
    assert json.loads(layout.publish_log_path.read_text(encoding="utf-8").splitlines()[-1])["outcome"] == "smoke-failed"


@pytest.mark.parametrize(
    "failing, expected_after",
    [
        ("stop_gateway", ["stop_gateway", "stop_gateway", "start_gateway", "prove_gateway"]),
        ("repoint", ["repoint", "stop_gateway", "start_gateway", "prove_gateway"]),
        ("swap_desktop_plugins", ["swap_desktop_plugins", "stop_gateway", "repoint", "start_gateway", "prove_gateway"]),
        ("start_gateway", ["start_gateway", "stop_gateway", "restore_desktop_plugins", "repoint", "start_gateway", "prove_gateway"]),
        ("prove_gateway", ["prove_gateway", "stop_gateway", "restore_desktop_plugins", "repoint", "start_gateway", "prove_gateway"]),
    ],
)
def test_switch_rolls_back_in_reverse_when_a_step_fails(layout, io, failing, expected_after):
    prepared(layout, io)
    failure = flu.StepResult(False, "forced") if failing in ("stop_gateway", "start_gateway", "prove_gateway") \
        else OSError("forced")
    io.fail[failing] = [failure] if failing in ("start_gateway", "prove_gateway") else failure  # the undo succeeds
    outcome = jump.run_switch(io, layout)
    assert outcome.exit_code == jump.EXIT_ROLLED_BACK and outcome.rolled_back
    assert "forced" in outcome.summary
    names = core(io)
    first = names.index(failing)
    after = names[first:]
    # the failing call, then the undo calls in order; resume always closes it
    assert after[: len(expected_after)] == expected_after, after
    assert after[-2:] == ["resume", "unlock"]
    assert io.link == "A", "the junction is back on the old slot"
    assert io.gateway_up and not io.swapped
    state = jump.load_state(layout)
    assert state["active"] == "A" and jump.read_active_file(layout) == "A"
    assert state["last_failure"]["error"].endswith("forced")
    assert [(h["kind"], h["outcome"], h["from_slot"], h["to_slot"]) for h in state["history"]] == [
        ("switch", "rolled_back", "A", "B")]
    assert json.loads(layout.publish_log_path.read_text(encoding="utf-8").splitlines()[-1])["outcome"] == "rolled-back"
    assert not layout.restart_pending_path.exists()


def test_a_failed_resume_after_a_good_switch_is_exit_5(layout, io):
    prepared(layout, io)
    io.fail["resume"] = flu.StepResult(False, "hermes resume failed (x)")
    outcome = jump.run_switch(io, layout)
    assert outcome.exit_code == jump.EXIT_RESUME_FAILED
    assert jump.load_state(layout)["active"] == "B"


def test_relaunch_desktop_runs_after_a_good_switch_and_clears_the_pending_file(layout, io):
    prepared(layout, io)
    outcome = jump.run_switch(io, layout, relaunch_desktop=True)
    assert outcome.exit_code == jump.EXIT_OK
    assert core(io)[-4:] == ["resume", "relaunch_desktop", "clear_restart_pending", "unlock"]


def test_the_switch_lock_refusal_changes_nothing(layout, io):
    prepared(layout, io)
    io.busy = True
    outcome = jump.run_switch(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED and "lock" in outcome.summary
    assert core(io) == ["lock"]


# --- back ----------------------------------------------------------------------------------


def test_back_returns_to_the_slot_that_last_ran(layout, io):
    prepared(layout, io)
    assert jump.run_switch(io, layout).exit_code == jump.EXIT_OK
    io.calls.clear()
    back = jump.run_switch(io, layout, kind="back")
    assert back.exit_code == jump.EXIT_OK, back
    assert ("repoint", "A") in io.calls and ("swap_desktop_plugins", "back") in io.calls
    state = jump.load_state(layout)
    assert state["active"] == "A" and [h["kind"] for h in state["history"]] == ["switch", "back"]
    assert state["slots"]["B"]["last_ran_sha"] == SHA_B


def test_back_refuses_a_slot_that_was_re_prepared(layout, io):
    prepared(layout, io)
    jump.run_switch(io, layout)
    assert jump.run_prepare(io, layout, to=SHA_C).exit_code == jump.EXIT_OK
    io.calls.clear()
    back = jump.run_switch(io, layout, kind="back")
    assert back.exit_code == jump.EXIT_REFUSED
    assert "no longer holds the version it last ran" in back.summary
    assert not {"pause", "stop_gateway", "repoint"} & set(io.names())


def test_back_refuses_when_nothing_ever_ran_in_the_other_slot(layout, io):
    prepared(layout, io)
    assert "never ran here" in jump.run_switch(io, layout, kind="back").summary


def test_history_keeps_only_the_last_ten_switches(layout, io):
    prepared(layout, io)
    for _ in range(6):
        assert jump.run_switch(io, layout).exit_code == jump.EXIT_OK
        assert jump.run_switch(io, layout, kind="back").exit_code == jump.EXIT_OK
    assert len(jump.load_state(layout)["history"]) == jump.HISTORY_LIMIT


# --- plans, status, cli --------------------------------------------------------------------


def test_without_apply_every_command_only_prints_a_plan(layout, io, capsys):
    prepared(layout, io)
    for argv in (("prepare",), ("switch",), ("back",), ("prepare", "--dry-run")):
        io.calls.clear()
        code = jump.main(parse(*argv), layout=layout, io=io, spawn=pytest.fail)
        out = capsys.readouterr().out
        assert code in (jump.EXIT_OK, jump.EXIT_REFUSED)
        assert "PLAN" in out or "refused" in out
        assert not {"lock", "pause", "stop_gateway", "repoint", "checkout", "fetch"} & set(io.names())
    assert jump.load_state(layout)["active"] == "A"


def test_prepare_with_apply_runs_it(layout, io, capsys):
    assert jump.main(parse("prepare", "--apply"), layout=layout, io=io) == 0
    assert "jump prepare ok slot B" in capsys.readouterr().out


def test_apply_and_dry_run_are_exclusive():
    with pytest.raises(SystemExit):
        parse("prepare", "--apply", "--dry-run")


def test_status_reports_both_slots_and_the_last_five_switches(layout, io, capsys):
    prepared(layout, io)
    for _ in range(4):
        jump.run_switch(io, layout, by="tester")
        jump.run_switch(io, layout, kind="back", by="tester")
    assert jump.main(parse("status"), layout=layout, io=io) == 0
    out = capsys.readouterr().out
    assert "active slot : A" in out and f"sha {SHA_A}" in out and f"slot B      : sha {SHA_B}" in out
    assert "ready" in out and out.count("by tester") == jump.STATUS_HISTORY
    assert jump.main(parse("status", "--json"), layout=layout, io=io) == 0
    report = json.loads(capsys.readouterr().out)
    assert_contract(report)
    assert report["active"] == "A" and len(report["history"]) == 8 and report["history"][0]["kind"] == "back"


def test_status_without_slots_says_so(tmp_path, capsys):
    bare = jump.Layout(tmp_path / "home")
    assert jump.main(parse("status"), layout=bare, io=FakeIO(bare)) == jump.EXIT_REFUSED
    assert "no slots yet" in capsys.readouterr().out


def test_switch_and_back_with_apply_run_from_the_helper_outside_the_slots(layout, io):
    seen = []

    def spawn(argv, env, detach):
        seen.append((argv, env, detach))
        return 0

    assert jump.main(parse("switch", "--apply", "--now", "--by", "gm"), layout=layout, io=io, spawn=spawn) == 0
    argv, env, detach = seen[0]
    helper_dir = Path(argv[4])
    assert helper_dir.parent == layout.helper_root
    for slot in jump.SLOT_NAMES:
        assert layout.slot_path(slot) not in helper_dir.parents
    assert argv[:3] == [jump.helper_python(), "-I", "-c"]
    assert argv[5:] == ["switch", "--by", "gm", "--now"]
    assert env["HERMES_HOME"] == str(layout.home) and "PYTHONPATH" not in env and detach is False
    jump.main(parse("back", "--apply", "--detach", "--relaunch-desktop"), layout=layout, io=io, spawn=spawn)
    assert seen[1][2] is True and "--relaunch-desktop" in seen[1][0]


def test_the_relay_keeps_the_helper_running_when_its_reader_has_gone(tmp_path, monkeypatch):
    """Desktop closes and its pipe breaks while the helper is still switching: the relay must not stop it."""
    marker = tmp_path / "finished.txt"
    code = "; ".join([
        "import sys, time",
        "print('ACCEPTED', flush=True)",
        "time.sleep(0.5)",
        "print('a later line', flush=True)",
        f"open({str(marker)!r}, 'w').write('done')",
        "sys.exit(3)",
    ])
    seen = []

    def broken_pipe(*args, **kwargs):
        seen.append(args)
        raise BrokenPipeError("the reader closed its end")

    monkeypatch.setattr(jump, "print", broken_pipe, raising=False)
    assert jump._relay([sys.executable, "-c", code], dict(os.environ), 0, str(tmp_path)) == 3
    assert marker.read_text(encoding="utf-8") == "done", "the helper ran to its end"
    assert seen[0][0].strip() == "ACCEPTED" and not any("later" in str(a) for a in seen), (
        "after the first failed write the relay stops writing and only drains")


# --- the helper copy -----------------------------------------------------------------------


def test_install_helper_copies_the_needed_files_once_and_keys_them_by_content(layout, tmp_path):
    source = Path(jump.__file__).resolve().parent
    first = jump.install_helper(layout)
    assert (first / ".complete").is_file()
    for name in jump.HELPER_FILES:
        assert (first / "hermes_cli" / name).read_bytes() == (source / name).read_bytes()
    assert (first / "hermes_cli" / "__init__.py").read_text(encoding="utf-8").startswith('"""Jump helper')
    assert jump.install_helper(layout) == first
    changed = tmp_path / "src"
    changed.mkdir()
    for name in jump.HELPER_FILES:
        (changed / name).write_bytes((source / name).read_bytes() + (b"# x\n" if name == "jump.py" else b""))
    second = jump.install_helper(layout, source_dir=changed)
    assert second != first and first.is_dir(), "a newer helper never overwrites one a switch may still run"


def test_the_helper_runs_in_its_own_python_with_no_slot_on_its_path(layout, tmp_path):
    import subprocess

    root = jump.install_helper(layout)
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import hermes_cli.jump as j, hermes_cli.jump_io as io, "
        "hermes_cli.update_lock as u, hermes_cli.force_live_update as f; "
        "print(j.__file__); print(io.__file__)"
    )
    proc = subprocess.run([jump.helper_python(), "-I", "-c", code, str(root)], capture_output=True, text=True,
                          cwd=str(layout.slots_root), check=False)
    assert proc.returncode == 0, proc.stderr
    paths = proc.stdout.split()
    assert all(Path(p).is_relative_to(root) for p in paths), paths


def test_adopt_run_from_inside_the_live_folder_detaches(layout, io, monkeypatch):
    monkeypatch.setattr(jump.sys, "executable", str(layout.junction / "venv" / "python.exe"))
    seen = []
    jump.main(parse("adopt", "--apply"), layout=layout, io=io, spawn=lambda a, e, d: seen.append(d) or 0)
    assert seen == [True]


def test_adopt_run_from_a_launcher_inside_the_live_folder_detaches(layout, io, monkeypatch):
    monkeypatch.setattr(jump, "_ancestor_images", lambda: [str(layout.junction / "bin" / "hermes.exe")])
    seen = []
    jump.main(parse("adopt", "--apply"), layout=layout, io=io, spawn=lambda a, e, d: seen.append(d) or 0)
    assert seen == [True]


# --- adopt ---------------------------------------------------------------------------------


@pytest.fixture
def live(tmp_path):
    """A real ``hermes-agent`` folder with a .git, and no state yet."""
    layout = jump.Layout(tmp_path / "home")
    (layout.junction / ".git").mkdir(parents=True)
    return layout


def adopt_io(live) -> FakeIO:
    io = FakeIO(live)
    io.link = None
    io.gateway_up = False
    return io


def test_adopt_renames_junctions_seeds_repairs_verifies_then_writes_state(live):
    io = adopt_io(live)
    io.heads["hermes-agent"] = SHA_C
    outcome = jump.run_adopt(io, live)
    assert outcome.exit_code == jump.EXIT_OK, outcome
    assert core(io) == [
        "lock", "wait_until_nothing_inside", "rename", "repoint", "seed_env", "repair_worktrees",
        "run_check", "run_check", "run_check", "unlock",
    ]
    assert ("rename", "hermes-agent", "A") in io.calls and ("repoint", "A") in io.calls
    assert [c[2] for c in io.calls if c[0] == "run_check"] == list(jump.CHECK_NAMES)
    state = jump.load_state(live)
    assert state["active"] == "A" and state["slots"]["A"]["sha"] == SHA_C and state["slots"]["A"]["adopted"]
    assert state["slots"]["B"]["sha"] is None
    assert jump.read_active_file(live) == "A"
    assert json.loads(live.publish_log_path.read_text(encoding="utf-8").splitlines()[-1])["outcome"] == "adopted"
    assert "gateway is still stopped" in outcome.summary


CHECKS = ["run_check", "run_check", "run_check"]


def test_adopt_records_the_remote_and_branch_the_live_repo_tracks(live):
    io = adopt_io(live)
    io.tracked = ("nous", "main")
    assert jump.run_adopt(io, live).exit_code == jump.EXIT_OK
    state = jump.load_state(live)
    assert (state["remote"], state["branch"]) == ("nous", "main")


def test_adopt_names_the_default_remote_when_the_live_repo_tracks_nothing(live):
    io = adopt_io(live)
    io.tracked = None
    outcome = jump.run_adopt(io, live)
    state = jump.load_state(live)
    assert (state["remote"], state["branch"]) == (jump.DEFAULT_REMOTE, jump.DEFAULT_BRANCH)
    assert f"tracking: {jump.DEFAULT_REMOTE}/{jump.DEFAULT_BRANCH}" in " ".join(outcome.notes)


@pytest.mark.parametrize(
    "failing, calls",
    [
        ("repoint", ["rename", "repoint", "rename"]),
        ("seed_env", ["rename", "repoint", "seed_env", "remove_junction", "rename"]),
        ("repair_worktrees",
         ["rename", "repoint", "seed_env", "repair_worktrees", "unseed_env", "remove_junction", "rename",
          "repair_worktrees"]),
        ("run_check:plugins",
         ["rename", "repoint", "seed_env", "repair_worktrees", *CHECKS, "unseed_env", "remove_junction", "rename",
          "repair_worktrees"]),
    ],
)
def test_adopt_undoes_every_step_in_reverse_when_one_fails(live, failing, calls):
    io = adopt_io(live)
    io.fail[failing] = OSError("forced") if failing == "repoint" else flu.StepResult(False, "forced")
    outcome = jump.run_adopt(io, live)
    assert outcome.exit_code == jump.EXIT_ROLLED_BACK and outcome.rolled_back, outcome
    assert [n for n in core(io) if n not in ("lock", "unlock", "wait_until_nothing_inside")] == calls
    assert not live.state_path.exists() and not live.active_slot_file.exists()
    assert json.loads(live.publish_log_path.read_text(encoding="utf-8").splitlines()[-1])["outcome"] == "undone"


def test_adopt_rename_failure_changes_nothing(live):
    io = adopt_io(live)
    io.fail["rename"] = PermissionError("a file inside is open")
    outcome = jump.run_adopt(io, live)
    assert outcome.exit_code == jump.EXIT_REFUSED and "nothing changed" in outcome.summary
    assert "repoint" not in io.names() and not live.state_path.exists()


@pytest.mark.parametrize(
    "setup, message",
    [
        (lambda io, layout: setattr(io, "gateway_up", True), "gateway is running"),
        (lambda io, layout: setattr(io, "gateway_up", False) or setattr(io, "desktop_up", True), "Desktop is running"),
        (lambda io, layout: setattr(io, "gateway_up", False) or setattr(io, "inside", ["pid 9 python.exe"]),
         "processes still run from inside"),
        (lambda io, layout: setattr(io, "gateway_up", False) or layout.slot_path("A").mkdir(parents=True), "already exists"),
        (lambda io, layout: setattr(io, "gateway_up", False) or jump.save_state(layout, jump.new_state("A", active_sha=SHA_A, now="t")),
         "already adopted"),
    ],
)
def test_adopt_refuses_unless_everything_is_quiet(live, setup, message):
    io = adopt_io(live)
    setup(io, live)
    outcome = jump.run_adopt(io, live)
    assert outcome.exit_code == jump.EXIT_REFUSED and message in outcome.summary, outcome
    assert not {"rename", "repoint", "seed_env"} & set(io.names())


def test_adopt_refuses_a_folder_that_is_already_a_junction(layout, io):
    assert "already" in jump.run_adopt(io, layout).summary


def test_the_adopt_refusal_names_the_gateway_pid_and_process(live):
    io = adopt_io(live)
    io.gateway_up = True
    outcome = jump.run_adopt(io, live)
    assert outcome.exit_code == jump.EXIT_REFUSED
    assert "gateway is running: stop it first" in outcome.summary
    assert f"pid {io.pid} python.exe" in outcome.summary, outcome.summary


def test_the_adopt_refusal_names_the_desktop_pid_and_process(live):
    io = adopt_io(live)
    io.gateway_up = False
    io.desktop_up = True
    outcome = jump.run_adopt(io, live)
    assert outcome.exit_code == jump.EXIT_REFUSED
    assert "Desktop is running: close it first" in outcome.summary
    assert f"pid {io.desktop_pid} Hermes.exe" in outcome.summary, outcome.summary


def test_a_lock_holder_is_named_from_the_lock_argv():
    """gateway.lock carries the gateway's own argv, so the refusal can name it without psutil."""
    record = {"kind": "gateway", "pid": 4242,
              "argv": ["C:\\Python311\\python.exe", "-m", "hermes_cli.main", "gateway", "run"]}
    assert jump_io.lock_holder_label(record) == "pid 4242 python.exe"


def test_a_lock_holder_with_no_argv_falls_back_to_the_record_kind():
    assert jump_io.lock_holder_label({"kind": "gateway", "pid": 77}) == "pid 77 gateway"
    assert jump_io.lock_holder_label({"kind": "gateway"}) is None
    assert jump_io.lock_holder_label(None) is None


def test_adopt_plan_changes_nothing(live, capsys):
    io = adopt_io(live)
    assert jump.main(parse("adopt"), layout=live, io=io, spawn=pytest.fail) == 0
    out = capsys.readouterr().out
    assert "PLAN rename" in out and "PLAN junction" in out and "worktree repair" in out
    assert not {"rename", "repoint", "lock"} & set(io.names())


def test_flu_helpers_are_reused_not_copied():
    assert jump.flu is flu


def test_the_adopt_plan_prints_the_manual_recovery_for_a_killed_helper(live, capsys):
    assert jump.main(parse("adopt"), layout=live, io=adopt_io(live), spawn=pytest.fail) == 0
    out = capsys.readouterr().out
    assert "if the helper is ever killed" in out
    assert f"ren {live.slot_path('A')} hermes-agent" in out and "stale lock" in out


def test_a_failed_adopt_names_the_manual_recovery(live):
    io = adopt_io(live)
    io.fail["repair_worktrees"] = flu.StepResult(False, "forced")
    outcome = jump.run_adopt(io, live)
    assert outcome.exit_code == jump.EXIT_ROLLED_BACK
    assert "Manual recovery" in outcome.summary and f"ren {live.slot_path('A')} hermes-agent" in outcome.summary


# --- hermes update on a slotted install ------------------------------------------------------

UPDATE_REFUSAL = "This install updates through `hermes jump` (Desktop: Settings > About > Hermes updates)"


def test_a_slotted_install_names_hermes_jump_as_its_update_path(layout):
    assert jump.slotted_install_refusal(layout) == UPDATE_REFUSAL


def test_an_install_without_slots_is_not_slotted(tmp_path):
    assert jump.slotted_install_refusal(jump.Layout(tmp_path / "home")) is None


def test_hermes_update_refuses_on_a_slotted_install_with_exit_2_and_touches_nothing(layout, monkeypatch, capsys):
    import types

    import hermes_cli.main as main_mod
    import hermes_constants

    monkeypatch.setattr(hermes_constants, "get_default_hermes_root", lambda: layout.home)
    monkeypatch.setattr(main_mod, "_update_preflight_handled", lambda args: pytest.fail("update ran"))
    monkeypatch.setattr(main_mod, "_install_hangup_protection", lambda **kw: pytest.fail("update ran"))
    with pytest.raises(SystemExit) as raised:
        main_mod.cmd_update(types.SimpleNamespace(gateway=False))
    assert raised.value.code == 2
    assert UPDATE_REFUSAL in capsys.readouterr().err


# --- status --json is the SPEC-J2 contract -----------------------------------------------------

def status_json(layout, io, capsys, *extra) -> dict:
    assert jump.main(parse("status", "--json", *extra), layout=layout, io=io) == 0
    return json.loads(capsys.readouterr().out)


def test_status_json_is_exactly_the_desktop_contract(layout, io, capsys):
    prepared(layout, io)
    io.subjects[SHA_A], io.subjects[SHA_B] = "the running one", "the next one"
    report = status_json(layout, io, capsys)
    assert_contract(report)
    assert report["active"] == "A" and report["busy"] is False and report["step"] is None
    a, b = report["slots"]["A"], report["slots"]["B"]
    assert a["sha"] == SHA_A and a["subject"] == "the running one"
    assert b == {"sha": SHA_B, "subject": "the next one", "prepared": True, "checks_ok": True,
                 "prepared_at": "t", "last_ran_sha": None}
    assert report["upstream"] == {"sha": SHA_C, "subject": "upstream tip", "behind_count": 3}
    assert report["restart_pending"] is False and report["history"] == [] and report["last_failure"] is None


def test_a_slot_that_does_not_exist_yet_is_all_nulls_and_falses(layout, io, capsys):
    report = status_json(layout, io, capsys)
    assert_contract(report)
    assert report["slots"]["B"] == {"sha": None, "subject": None, "prepared": False, "checks_ok": False,
                                    "prepared_at": None, "last_ran_sha": None}


def test_a_slot_whose_prepare_failed_is_not_prepared_and_its_checks_are_not_ok(layout, io, capsys):
    io.fail["run_check:plugins"] = flu.StepResult(False, "plugins FAILED")
    jump.run_prepare(io, layout)
    b = status_json(layout, io, capsys)["slots"]["B"]
    assert b["sha"] == SHA_B and b["prepared"] is False and b["checks_ok"] is False


def test_busy_and_step_come_from_the_lock_and_the_progress_prepare_writes(layout, io, capsys):
    seen = []
    original = io.install_python

    def while_installing(slot):
        io.busy = False  # the fake lock is already held by this very run; the lock holder is what status reads
        report = status_json_now(layout, io)
        seen.append(report)
        return original(slot)

    def status_json_now(layout_, io_):
        io_.busy = True
        try:
            import contextlib
            import io as stdio

            buffer = stdio.StringIO()
            with contextlib.redirect_stdout(buffer):
                assert jump.main(parse("status", "--json"), layout=layout_, io=io_) == 0
            return json.loads(buffer.getvalue())
        finally:
            io_.busy = False

    io.install_python = while_installing
    jump.run_prepare(io, layout)
    assert seen[0]["busy"] is True and seen[0]["step"] == "installing Python dependencies"
    assert_contract(seen[0])
    after = status_json(layout, io, capsys)
    assert after["busy"] is False and after["step"] is None


def test_a_stale_preparing_marker_without_a_live_lock_is_not_busy(layout, io, capsys):
    state = jump.load_state(layout)
    state["slots"]["B"].update({"state": "preparing", "step": "packing Desktop"})
    jump.save_state(layout, state)
    report = status_json(layout, io, capsys)
    assert report["busy"] is False and report["step"] is None


def test_history_is_newest_first_with_every_outcome_and_adopt_is_a_kind(layout, io, capsys):
    prepared(layout, io)
    assert jump.run_switch(io, layout, by="one").exit_code == jump.EXIT_OK
    io.fail["start_gateway"] = [flu.StepResult(False, "forced")]
    assert jump.run_switch(io, layout, kind="back", by="two").exit_code == jump.EXIT_ROLLED_BACK
    state = jump.load_state(layout)
    state["history"].insert(0, {"at": "t0", "kind": "adopt", "by": "gm", "from_slot": None, "to_slot": "A",
                                "from_sha": SHA_A, "to_sha": SHA_A, "outcome": "ok"})
    jump.save_state(layout, state)
    report = status_json(layout, io, capsys)
    assert_contract(report)
    assert [(h["kind"], h["by"], h["outcome"]) for h in report["history"]] == [
        ("back", "two", "rolled_back"), ("switch", "one", "ok"), ("adopt", "gm", "ok")]
    assert report["history"][1]["from"] == SHA_A and report["history"][1]["to"] == SHA_B
    assert isinstance(report["last_failure"], str) and "forced" in report["last_failure"]


def test_restart_pending_is_reported(layout, io, capsys):
    jump.atomic_write_json(layout.restart_pending_path, {"slot": "B"})
    assert status_json(layout, io, capsys)["restart_pending"] is True


def test_upstream_is_null_without_a_tracking_ref(layout, io, capsys):
    io.upstream_info = None
    assert status_json(layout, io, capsys)["upstream"] is None


def test_plain_status_never_touches_the_network_and_fetch_does_it_once_with_a_timeout(layout, io, capsys):
    status_json(layout, io, capsys)
    assert "fetch_upstream" not in io.names()
    io.calls.clear()
    status_json(layout, io, capsys, "--fetch")
    assert [c for c in io.calls if c[0] == "fetch_upstream"] == [("fetch_upstream", "origin", "force/carry", 60)]
    assert io.names().index("fetch_upstream") < io.names().index("upstream"), "fetch first, then read the ref"


def test_a_failed_fetch_still_answers_with_the_stale_ref_and_says_so_on_stderr(layout, io, capsys):
    io.fetch_error = "git fetch origin force/carry failed: offline"
    assert jump.main(parse("status", "--json", "--fetch"), layout=layout, io=io) == 0
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert_contract(report)
    assert report["upstream"] is not None
    assert "offline" in captured.err


def test_status_without_slots_exits_2_with_a_plain_message(tmp_path, capsys):
    bare = jump.Layout(tmp_path / "home")
    assert jump.main(parse("status", "--json"), layout=bare, io=FakeIO(bare)) == jump.EXIT_REFUSED
    assert "no slots yet" in capsys.readouterr().out


def test_adopt_records_an_adopt_entry_in_the_history_with_who_did_it(live):
    io = adopt_io(live)
    assert jump.run_adopt(io, live, by="gm").exit_code == jump.EXIT_OK
    [entry] = jump.load_state(live)["history"]
    assert (entry["kind"], entry["by"], entry["outcome"], entry["to_slot"]) == ("adopt", "gm", "ok", "A")


# --- prepare --auto ---------------------------------------------------------------------------

FORBIDDEN_FOR_AUTO = {"pause", "resume", "stop_gateway", "start_gateway", "repoint", "swap_desktop_plugins",
                      "write_restart_pending", "restore_desktop_plugins", "relaunch_desktop"}


def auto_log(layout):
    return [json.loads(x) for x in layout.publish_log_path.read_text(encoding="utf-8").splitlines()]


def test_auto_fetches_the_recorded_tracking_ref_and_prepares_exactly_that_tip(layout, io):
    io.resolved = SHA_C
    outcome = jump.run_auto(io, layout)
    assert outcome.exit_code == jump.EXIT_OK, outcome.summary
    assert ("fetch", "B", "origin", "force/carry") in io.calls and io.fetch_timeouts[0] == 60
    assert ("resolve_sha", "B", None) in io.calls and ("resolve_sha", "B", SHA_C) in io.calls, (
        "the fetched tip is resolved once, then that exact sha is what gets built")
    state = jump.load_state(layout)
    assert state["slots"]["B"]["sha"] == SHA_C and state["slots"]["B"]["ready"] is True
    assert state["active"] == "A"
    assert "prepared slot B" in outcome.summary


def test_auto_uses_the_remote_and_branch_adopt_recorded(layout, io):
    state = jump.load_state(layout)
    state["remote"], state["branch"] = "nous", "main"
    jump.save_state(layout, state)
    jump.run_auto(io, layout)
    assert ("fetch", "B", "nous", "main") in io.calls


def test_auto_never_switches_and_never_touches_the_active_slot_or_the_gateway(layout, io):
    jump.run_auto(io, layout)
    assert not FORBIDDEN_FOR_AUTO & set(io.names())
    assert not {"fetch_upstream", "upstream"} & set(io.names()), "no write into the active checkout's repository"
    assert io.slots_touched() == {"B"}
    assert io.gateway_up and jump.read_active_file(layout) == "A"


def test_auto_lowers_the_process_priority_before_it_does_anything_else(layout, io):
    jump.run_auto(io, layout)
    assert io.names()[0] == "lower_priority"


def test_auto_says_nothing_to_do_and_exits_0_when_the_spare_already_holds_the_tip_with_checks_ok(layout, io):
    io.resolved = SHA_B
    prepared(layout, io, sha=SHA_B)
    io.calls.clear()
    outcome = jump.run_auto(io, layout)
    assert outcome.exit_code == jump.EXIT_OK and outcome.summary.startswith("jump prepare --auto: nothing to do")
    assert "slot B already holds" in outcome.summary
    assert not {"checkout", "install_python", "complete_source", "install_desktop"} & set(io.names())
    assert auto_log(layout)[-1]["outcome"] == "nothing-to-do" and auto_log(layout)[-1]["by"] == "auto"


def test_auto_has_nothing_to_do_when_the_active_slot_already_runs_the_tip(layout, io):
    io.resolved = SHA_A
    outcome = jump.run_auto(io, layout)
    assert outcome.exit_code == jump.EXIT_OK and "nothing to do" in outcome.summary and "active slot" in outcome.summary
    assert "checkout" not in io.names()


def test_auto_retries_a_spare_that_holds_the_tip_but_never_passed_its_checks(layout, io):
    io.resolved = SHA_B
    state = jump.load_state(layout)
    state["slots"]["B"].update({"sha": SHA_B, "ready": False, "checks": {"version": {"ok": False, "detail": "x"}}})
    jump.save_state(layout, state)
    assert jump.run_auto(io, layout).exit_code == jump.EXIT_OK
    assert "checkout" in io.names()


def refuse_not_slotted(tmp_path):
    bare = jump.Layout(tmp_path / "home")
    return bare, FakeIO(bare)


def refuse_lock_held(layout, io):
    io.busy = True
    return layout, io


def refuse_restart_pending(layout, io):
    jump.atomic_write_json(layout.restart_pending_path, {"slot": "B"})
    io.desktop_up = True
    return layout, io


def refuse_low_disk(layout, io):
    io.free_gb = 3.0
    return layout, io


def refuse_fetch_failed(layout, io):
    io.fail["fetch"] = jump.JumpRefused("git fetch origin force/carry failed: offline")
    return layout, io


def refuse_no_tracking_ref(layout, io):
    io.fail["resolve_sha"] = jump.JumpRefused("cannot resolve origin/force/carry in slot B")
    return layout, io


@pytest.mark.parametrize("make, reason", [
    (refuse_lock_held, "another update holds the lock"),
    (refuse_restart_pending, "Desktop is still running"),
    (refuse_low_disk, "free disk"),
    (refuse_fetch_failed, "offline"),
    (refuse_no_tracking_ref, "cannot resolve origin/force/carry"),
])
def test_each_auto_refusal_is_exit_2_with_a_reason_and_changes_nothing(layout, io, make, reason):
    layout, io = make(layout, io)
    outcome = jump.run_auto(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED and reason in outcome.summary, outcome.summary
    assert not FORBIDDEN_FOR_AUTO & set(io.names()) and "checkout" not in io.names()
    assert jump.load_state(layout)["slots"]["B"]["sha"] is None
    assert auto_log(layout)[-1]["by"] == "auto" and auto_log(layout)[-1]["outcome"] == "refused"


def test_auto_on_an_install_that_is_not_slotted_is_exit_2(tmp_path, capsys):
    bare, fake = refuse_not_slotted(tmp_path)
    assert jump.main(parse("prepare", "--auto"), layout=bare, io=fake) == jump.EXIT_REFUSED
    err = capsys.readouterr().err
    assert "REFUSED:" in err and "no slots yet" in err


def test_the_low_disk_threshold_is_configurable_and_the_default_is_15_gb(layout, io):
    assert jump.AUTO_MIN_FREE_GB == 15
    io.free_gb, io.min_free_gb = 20.0, 25.0
    outcome = jump.run_auto(io, layout)
    assert outcome.exit_code == jump.EXIT_REFUSED and "25" in outcome.summary and "20" in outcome.summary


def test_a_failed_auto_build_is_exit_1_and_sets_last_failure_for_status(layout, io, capsys):
    io.fail["install_python"] = flu.StepResult(False, "uv sync exploded")
    outcome = jump.run_auto(io, layout)
    assert outcome.exit_code == jump.EXIT_FAILED and "uv sync exploded" in outcome.summary
    state = jump.load_state(layout)
    assert "uv sync exploded" in state["last_failure"]["error"] and state["last_failure"]["kind"] == "prepare"
    assert auto_log(layout)[-1]["outcome"] == "failed" and auto_log(layout)[-1]["by"] == "auto"
    capsys.readouterr()
    jump.main(parse("status", "--json"), layout=layout, io=io)
    assert "uv sync exploded" in json.loads(capsys.readouterr().out)["last_failure"]


def test_a_successful_prepare_clears_an_earlier_prepare_failure(layout, io):
    io.fail["install_python"] = [flu.StepResult(False, "boom")]
    assert jump.run_auto(io, layout).exit_code == jump.EXIT_FAILED
    assert jump.run_auto(io, layout).exit_code == jump.EXIT_OK
    assert "last_failure" not in jump.load_state(layout)


def test_auto_takes_no_other_arguments_and_implies_apply(layout, io, capsys):
    for extra in (("--to", SHA_B), ("--skip-desktop",), ("--dry-run",)):
        assert jump.main(parse("prepare", "--auto", *extra), layout=layout, io=io) == jump.EXIT_REFUSED
        assert "--auto takes no other arguments" in capsys.readouterr().err
    assert not io.calls
    assert jump.main(parse("prepare", "--auto"), layout=layout, io=io) == jump.EXIT_OK
    assert jump.load_state(layout)["slots"]["B"]["ready"] is True


def test_the_auto_exit_code_is_the_only_contract_the_summary_line_says_which_case_it_was(layout, io, capsys):
    assert jump.main(parse("prepare", "--auto"), layout=layout, io=io) == 0
    assert "prepared slot B" in capsys.readouterr().out
