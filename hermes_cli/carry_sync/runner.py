"""The run lock, the step loop, the status file and the run records of the upstream sync.

``status.json`` beside the workflow file is the contract other surfaces read (the CLI, the
Desktop updates panel). Its ``state`` is one of:

- ``current``: carry has everything upstream has.
- ``published``: a merge that needed nobody passed verify and was pushed to carry.
- ``awaiting_review``: a merge someone resolved was pushed to the review branch.
- ``merged``: the merge is done and verified but the workflow pushes nothing.
- ``behind``: the workflow only measures.
- ``conflicts``: the merge stopped; ``conflicts`` lists the files someone has to resolve.
- ``held``: the sync touched nothing (low disk, or the worktree holds someone's work).
- ``failed``: a step failed; ``detail`` says which and why, ``failing_since`` since when.

``alarm`` is a sentence once carry is more than ``alarm_after_days`` behind, or the sync has
been failing that long, and null otherwise.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from hermes_cli._subprocess_compat import IS_WINDOWS
from hermes_cli.auth import _file_lock
from hermes_cli.carry_sync.gitrun import Git, GitError
from hermes_cli.carry_sync.kick import write_next_check
from hermes_cli.carry_sync.steps import RUNS_FOLDER, STEPS, Run, StepResult, SyncError
from hermes_cli.carry_sync.workflow import Workflow
from pm.paths import install_root

logger = logging.getLogger(__name__)

STATUS_VERSION = 1
STATUS_FILE = "status.json"
LOCK_FILE = "run.lock"
KEEP_RUNS = 30
# How soon a run that broke before it could read its interval is tried again.
RETRY_HOURS = 6.0
_STAMP = "%Y%m%dT%H%M%SZ"
_SETTLED = frozenset({"current", "published"})
_MEASURED = ("upstream_sha", "carry_sha", "behind", "ahead", "behind_days")
_ALARM_REASON = {
    "conflicts": "{count} files need a manual merge in {worktree}",
    "awaiting_review": "the merge is on {published_ref}, waiting for review",
    "merged": "the merge is done in {worktree} but the workflow pushes nothing",
    "behind": "the workflow only measures",
}


def _iso(when: float) -> str:
    return datetime.fromtimestamp(when, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(text: str) -> float:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()


def read_status(state_dir: Path) -> dict[str, Any] | None:
    """The last status written, or None when the sync has never finished a run here."""
    try:
        data = json.loads((state_dir / STATUS_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(target: Path, data: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    scratch.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(scratch, target)


def _lower_priority() -> None:
    """Idle CPU and lowest disk priority for this process and the git and check children it starts.

    A merge of thousands of commits is mostly disk work, so the disk priority matters as much.
    """
    import psutil

    me = psutil.Process()
    try:
        me.nice(psutil.IDLE_PRIORITY_CLASS if IS_WINDOWS else 19)
        if IS_WINDOWS:
            me.ionice(psutil.IOPRIO_VERYLOW)
        elif hasattr(psutil, "IOPRIO_CLASS_IDLE"):
            me.ionice(psutil.IOPRIO_CLASS_IDLE)
    except (psutil.Error, OSError):
        logger.warning("upstream sync could not lower its priority (continuing)", exc_info=True)


def _alarm(wf: Workflow, status: dict[str, Any], now: float) -> str | None:
    state = status["state"]
    if state in _SETTLED:
        return None
    behind_days = status.get("behind_days") or 0.0
    failing_days = (now - _epoch(status["failing_since"])) / 86400 if status["failing_since"] else 0.0
    if behind_days < wf.alarm_after_days and failing_days < wf.alarm_after_days:
        return None
    reason = _ALARM_REASON.get(state, "{detail}").format(
        count=len(status["conflicts"]), worktree=status["worktree"],
        published_ref=status["published_ref"], detail=status["detail"])
    if status.get("behind"):
        lead = f"{wf.carry.name} is {status['behind']:,} commits ({behind_days:.1f} days) behind {wf.upstream.name}"
    else:
        lead = f"the upstream sync has not worked since {status['failing_since']}"
    return f"{lead}: {reason}"


def _status(wf: Workflow, run: Run, previous: dict[str, Any], state: str, detail: str,
            steps: list[dict[str, Any]]) -> dict[str, Any]:
    facts = run.facts
    status: dict[str, Any] = {
        "version": STATUS_VERSION,
        "state": state,
        "detail": detail,
        "checked_at": _iso(run.now),
        "next_check_at": _iso(run.now + wf.check_every_hours * 3600),
        "upstream": wf.upstream.name,
        "carry": wf.carry.name,
        "worktree": str(wf.worktree),
        "branch": wf.sync_branch,
        # A run that failed before it measured keeps the last numbers and says they are old.
        **{key: facts.get(key, previous.get(key)) for key in _MEASURED},
        "stale": "behind" not in facts,
        "head_sha": facts.get("head_sha"),
        "merge_head": facts.get("merge_head"),
        "conflicts": facts.get("conflicts", []),
        "rerere_resolved": facts.get("rerere_resolved", []),
        "published_ref": facts.get("published_ref"),
        "clean_head": facts.get("clean_head", previous.get("clean_head")),
        "review_head": facts.get("review_head", previous.get("review_head")),
        "card": facts.get("card") or (previous.get("card") if state == "conflicts" else None),
        "failing_since": (previous.get("failing_since") or _iso(run.now)) if state == "failed" else None,
        "steps": steps,
    }
    status["alarm"] = _alarm(wf, status, run.now)
    return status


def _prune_runs(folder: Path) -> None:
    width = len(time.strftime(_STAMP, time.gmtime(0)))
    stamps = sorted({entry.name[:width] for entry in folder.iterdir()})
    for old in stamps[:-KEEP_RUNS]:
        for entry in folder.glob(f"{old}*"):
            entry.unlink(missing_ok=True)


def _running_install(wf: Workflow) -> str | None:
    """Why this workflow may not run: it would fetch or merge inside the tree Hermes runs from."""
    install = install_root().resolve()
    for label, path in (("repo", wf.repo), ("worktree", wf.worktree)):
        resolved = path.resolve()
        if resolved == install or install in resolved.parents:
            return (f"{label} {path} is the running install ({install}). The sync only works in a"
                    " separate checkout; nothing was touched")
    return None


def _run_steps(wf: Workflow, say: Callable[[str], None]) -> dict[str, Any]:
    now = time.time()
    previous = read_status(wf.state_dir) or {}
    run = Run(wf=wf, git=Git(wf.repo), now=now, stamp=time.strftime(_STAMP, time.gmtime(now)),
              clean_head=previous.get("clean_head"), review_head=previous.get("review_head"))
    steps: list[dict[str, Any]] = []
    refusal = _running_install(wf)
    state, detail = ("failed", refusal) if refusal else ("", "")
    if refusal:
        say(refusal)
    for name in () if refusal else wf.steps:
        began = time.monotonic()
        try:
            result = STEPS[name](run)
        except (SyncError, GitError, OSError) as exc:
            result = StepResult(str(exc), final="failed")
        except Exception as exc:
            # The child has nobody watching: a bug in a step still has to end in the status file.
            logger.exception("upstream sync step %s broke", name)
            result = StepResult(f"{name} broke: {type(exc).__name__}: {exc}", final="failed")
        steps.append({
            "name": name, "ok": result.final != "failed",
            "seconds": round(time.monotonic() - began, 1), "detail": result.detail})
        say(f"{name}: {result.detail}")
        detail = result.detail
        if result.final:
            state = result.final
            break
    status = _status(wf, run, previous, state or ("merged" if run.merged else "behind"), detail, steps)
    _write_json(wf.state_dir / STATUS_FILE, status)
    try:
        _write_json(wf.state_dir / RUNS_FOLDER / f"{run.stamp}.json", status)
        _prune_runs(wf.state_dir / RUNS_FOLDER)
    except OSError:
        # The status above is the record that counts; housekeeping must not turn it into a failure.
        logger.warning("upstream sync could not keep its run record", exc_info=True)
    return status


def record_failure(state_dir: Path, detail: str, *, alarm: str) -> dict[str, Any]:
    """A run that broke outside its steps is still a failed status with an alarm, never a silent stop.

    The next check moves out by the default interval, so a broken setup is not retried on every start.
    """
    previous = read_status(state_dir) or {}
    when = time.time()
    status = {
        **previous,
        "version": STATUS_VERSION,
        "state": "failed",
        "detail": detail,
        "checked_at": _iso(when),
        "next_check_at": _iso(when + RETRY_HOURS * 3600),
        "stale": True,
        "failing_since": previous.get("failing_since") or _iso(when),
        "steps": [],
        "alarm": alarm,
    }
    write_next_check(state_dir, when + RETRY_HOURS * 3600)
    _write_json(state_dir / STATUS_FILE, status)
    return status


def run_sync(wf: Workflow, *, background: bool = False,
             say: Callable[[str], None] | None = None) -> dict[str, Any]:
    """One pass of the workflow under the run lock; returns the status it wrote.

    ``{"state": "running"}`` when another pass holds the lock: nothing was read or written.
    ``background`` is the start path's form: wait out the start of Hermes first.
    """
    with ExitStack() as stack:
        try:
            stack.enter_context(_file_lock(
                wf.state_dir / LOCK_FILE, threading.local(), 1.0, "another upstream sync is running"))
        except TimeoutError:
            return {"state": "running"}
        try:
            # Written before the work, so a start of Hermes during a long run does not spawn again.
            write_next_check(wf.state_dir, time.time() + wf.check_every_hours * 3600)
            _lower_priority()
            if background:
                time.sleep(wf.start_delay_seconds)
            return _run_steps(wf, say or (lambda line: None))
        except Exception as exc:
            # The background child's output goes nowhere: what broke has to land in the status file.
            logger.exception("upstream sync broke outside its steps")
            detail = f"the sync broke outside its steps: {type(exc).__name__}: {exc}"
            return record_failure(wf.state_dir, detail, alarm=detail)
