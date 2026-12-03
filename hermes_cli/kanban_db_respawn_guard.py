"""Respawn guard: the per-card decision whether a ready/review task may be
re-spawned on this tick.

Split out of ``hermes_cli.kanban_db_dispatch``; origin-resident helpers are
reached late-bound via ``_kb`` (import-cycle breaking) so monkeypatching
``kanban_db.<name>`` keeps working. ``kanban_db_dispatch`` re-imports
:func:`check_respawn_guard` at the bottom of the module — callers and tests
keep reading/patching ``kanban_db_dispatch.check_respawn_guard``.
"""

from __future__ import annotations

import re
import sqlite3
import time
from typing import Any
from typing import Iterator
from typing import Optional

# Patterns in a failed run's recorded error that indicate a quota / auth
# blocker. These errors won't resolve by retrying immediately — auto-block
# instead. The auth family is a curated list, not an open `auth\w*` stem: that
# stem also matched ordinary English words like "author"/"authored"/
# "authoring"/"authoritative" in worker progress prose, parking a healthy card
# forever (#117009).
_RESPAWN_BLOCKER_RE = re.compile(
    r"\b(quota|rate[\s_\-]?limit|429|403|"
    r"auth|authenticat(?:e|es|ed|ing|ion)|authoriz(?:e|es|ed|ing|ation)|"
    r"authoris(?:e|es|ed|ing|ation)|authz|"
    r"unauthorized|forbidden|billing|subscription|"
    r"access[\s_]denied|permission[\s_]denied|"
    r"invalid[\s_]api[\s_]key)\b",
    re.IGNORECASE,
)

# A run that finished, or handed the card back without failing. Stale quota
# text from an earlier attempt is not a reason to park the next spawn.
# A real auth failure on the latest run is not in this set, so it still holds.
_NON_FAILURE_RUN_OUTCOMES = frozenset({
    "completed",
    "review_requested",
    "changes_requested",
    "approved",
})

# Within this window a completed run counts as "recent proof"; don't re-spawn.
_RESPAWN_GUARD_SUCCESS_WINDOW = 3600  # 1 hour

# Within this window a GitHub PR URL in a comment blocks re-spawn.
_RESPAWN_GUARD_PR_WINDOW = 86400  # 24 hours

_RESPAWN_GUARD_PR_URL_RE = re.compile(
    r"https?://github\.com/[^/\s]+/[^/\s]+/pull/\d+",
    re.IGNORECASE,
)


def check_respawn_guard(
    conn: sqlite3.Connection, task_id: str, *, lane: str = "ready",
) -> Optional[str]:
    """Return a guard reason if ``task_id`` should NOT be re-spawned, else None.

    Called per ready/review row before any claim attempt. Priority order:
    ``"infrastructure_cooldown"`` (latest run is a ``spawn_failed`` the host
    refused — no restart-safe scope — within the cooldown; never counted),
    ``"rate_limit_cooldown"`` (latest run ``rate_limited`` within the cooldown;
    checked BEFORE ``blocker_auth`` because the run's own recorded error is
    quota-flavored and would otherwise park the task forever — that path never
    increments ``consecutive_failures``), ``"blocker_auth"`` (the evidence
    picked by ``_blocker_evidence`` matches a quota/auth pattern while the
    task's ``last_failure_error`` stamp still stands — ``unblock_task``,
    ``complete_task`` or ``assign_task`` to a different profile NULLs the stamp, and a cleared
    stamp is the operator's "retry"; the breaker still trips eventually), then
    for the ready lane only ``"recent_success"`` (completed run within the window, unless
    a re-queue event arrived after it — a deliberate re-run) and ``"active_pr"``
    (PR URL in a recent comment BY THE CARD'S OWN WORKER; re-spawning risks a
    duplicate PR — unless a handoff event followed the comment: the named
    profile must work on that PR, or a DELIBERATE re-queue followed it — a
    dependency hand-back, an unblock, or a promote after a run that ended
    ``blocked``. An automatic re-queue (crash, reclaim, timeout) still guards). The
    review lane skips the last two: they are
    the *inputs* to a review handoff. Stale / dead claim locks are NOT a guard reason — the reclaim
    passes own those.
    """
    row = conn.execute(
        "SELECT last_failure_error, completion_contract, assignee FROM tasks WHERE id = ?",
        (task_id,),
    ).fetchone()
    if row is None:
        return None
    assignee = _kb._lossy_text(row["assignee"]) or ""

    now = int(time.time())

    # 1. Rate-limit cooldown — see docstring for why this precedes blocker_auth.
    #    LATEST run only: a newer crash/completion supersedes the rate-limit run.
    #    An infrastructure spawn refusal (#114720) shares the cooldown: the host
    #    condition is not the card's (its text may still say 403), so it retries
    #    forever, spaced, and reaches neither the breaker nor blocker_auth.
    rl_cooldown = _kb._resolve_rate_limit_cooldown_seconds()
    latest_run = conn.execute(
        "SELECT outcome, ended_at, metadata, error FROM task_runs "
        "WHERE task_id = ? AND ended_at IS NOT NULL "
        "ORDER BY ended_at DESC, id DESC LIMIT 1",  # runs end on whole seconds: the later insert wins a tie
        (task_id,),
    ).fetchone()
    infrastructure = (latest_run is not None and latest_run["outcome"] == "spawn_failed"
                      and bool(_kb._json_dict(latest_run["metadata"]).get("infrastructure")))
    ended_at = _kb._to_epoch(latest_run["ended_at"]) if infrastructure else None
    if rl_cooldown > 0 and ended_at is not None and (now - ended_at) < rl_cooldown:
        return "infrastructure_cooldown"
    if latest_run is not None and latest_run["outcome"] == "rate_limited":
        if rl_cooldown <= 0:
            # Cooldown disabled — respawn immediately, skipping blocker_auth so
            # the stamped rate-limit text doesn't re-trap the task.
            return None
        ended_at = _kb._to_epoch(latest_run["ended_at"])
        if ended_at is not None and (now - ended_at) < rl_cooldown:
            return "rate_limit_cooldown"
        # Cooldown elapsed — return early so blocker_auth doesn't catch the
        # stamped rate-limit text; this path intentionally retries forever
        # (spaced by the cooldown) until quota returns or a real run supersedes it.
        return None

    # 2. Quota / auth blocker: retrying immediately will not help.  The text
    #    judged is normally the LATEST ended run's own ``error`` (fallbacks in
    #    ``_blocker_evidence``), not the task-level ``last_failure_error``:
    #    that stamp is only written on failures and cleared only on success,
    #    unblock, a manual reclaim, reassignment or a board transfer, so a later run ending ``blocked``/
    #    ``review_requested``/``changes_requested`` leaves a stale quota
    #    string parked over evidence that no longer holds it (#119070).  The
    #    stamp still gates the match (``_blocker_evidence`` returns None while
    #    it is NULL) because NULLing it is the operator's "retry"; without the
    #    gate, a cleared task would re-park on the same run's error with no CLI
    #    escape left.  A plain crash is different: its
    #    persisted error includes the worker's last captured output, which is
    #    context rather than a diagnosis and may contain benign commands such
    #    as ``claude auth status`` (#117097).
    err = _blocker_evidence(row["last_failure_error"], latest_run)
    latest_outcome = latest_run["outcome"] if latest_run is not None else None
    # A later non-failure end (completed, review_requested, changes_requested,
    # approved) supersedes a stale quota stamp. Only a failure on the latest
    # run may park the next spawn on that text. A spawn_failed infrastructure
    # outcome is not an auth blocker.
    if (
        err
        and latest_outcome not in _NON_FAILURE_RUN_OUTCOMES
        and latest_outcome != "crashed"
        and not infrastructure
        and _RESPAWN_BLOCKER_RE.search(err)
    ):
        return "blocker_auth"

    # Review-lane spawns stop here: a recent completed run and a fresh PR URL
    # are the canonical *inputs* to a review handoff, not duplicate-work signals.
    if lane == "review":
        return None

    # 3. Completed run within guard window. Exception: an explicit re-queue
    #    AFTER that success (done→ready drag, re-promotion, unblock, reclaim) is
    #    a deliberate "run it again" — otherwise a manual done→ready would sit
    #    silently held until the window elapses.
    success = max((t for t, _ in _rows_since(
        conn, "task_runs", task_id, now - _RESPAWN_GUARD_SUCCESS_WINDOW, "AND outcome = 'completed'")), default=None)
    if success is not None and not any(_rows_since(
            conn, "task_events", task_id, success, "AND kind IN ('status', 'promoted', 'unblocked', 'reclaimed')")):
        return "recent_success"

    # 4. GitHub PR URL in a recent comment — the prior worker already opened a PR.
    #    Only the card's OWN worker's comment counts (#active_pr authorship): on a
    #    conductor card (gate, review, merge) the PR URL is the subject of the work
    #    and is normally posted by OTHER profiles — the builder handing its SHA
    #    back, an operator, the reviewer — so another profile's comment must not
    #    park the card for the whole window. See ``_comment_is_own_worker``.
    #    Exception 1: a handoff AFTER the newest own PR comment (operator reassign,
    #    reviewer changes_requested, review reopen) names the profile that must
    #    now work on THAT PR — a closer or the implementer finishing it, not a
    #    duplicate implementation (#111910). A crash/reclaim is not a handoff,
    #    so the worker that opened the PR is still not re-spawned against it.
    #    Exception 2: a dependency hand-back AFTER the newest own PR comment — the
    #    worker named a PR and then parked the card on ANOTHER card's unfinished
    #    work. See the ``dependency_wait`` block below.
    #    Which comments count follows the card's LANE as well as the author
    #    (#146075 review): an operator/app note is the SUBJECT of the work on a
    #    card that cannot publish a PR, and the duplicate-PR risk on one that
    #    can. See ``_task_publishes_pr`` — resolved once per card per tick.
    publishes_pr = _task_publishes_pr(conn, task_id, row)
    own_pr_times = [t for t, c in _rows_since(
                        conn, "task_comments", task_id, now - _RESPAWN_GUARD_PR_WINDOW,
                        cols=", body, author, created_at AS raw_created_at",
                        unreadable=now)  # duplicate-PR risk: fail closed
                    if _RESPAWN_GUARD_PR_URL_RE.search(_kb._lossy_text(c["body"]) or "")
                    and _comment_is_own_worker(
                        conn, task_id, _guard_worker_owner(conn, task_id, assignee),
                        c["author"], c["raw_created_at"], publishes_pr=publishes_pr)]
    if own_pr_times:
        newest_own = max(own_pr_times)
        # Strictly after: a same-second tie stays guarded (fail closed).
        if any(_is_handoff_event(e["kind"], e["payload"]) for _, e in _rows_since(
                conn, "task_events", task_id, newest_own,
                "AND kind IN ('assigned', 'changes_requested', 'review_reopened')", cols=", kind, payload", strict=True)):
            return None
        # Exception 2 — dependency hand-back. The worker named a PR and then
        # parked the card on ANOTHER card's unfinished work (``dependency_wait``,
        # written by ``kanban_db.block_task(kind='dependency')``). That is the
        # conductor/gate shape: the PR it names is the SUBJECT of the gate and
        # belongs to the card it is waiting on, so its own run report is not
        # evidence that THIS worker opened a PR. ``recompute_ready`` promotes the
        # card back to ready when the parent lands — a fresh dispatch on the
        # parent's new work, not a retry of the run that named the PR.
        if any(_rows_since(
                conn, "task_events", task_id, newest_own,
                "AND kind = 'dependency_wait'", strict=True)):
            return None
        # Exception 3 — a DELIBERATE re-queue after the newest own PR comment.
        # ``unblocked`` is written only by an unblock (``hermes kanban unblock``,
        # the dashboard, an agent's ``kanban_unblock`` tool), never by the
        # dispatcher's retry path — that writes ``reclaimed``/failure evidence —
        # so it is someone saying "run this card again". Without this, a worker
        # that asked for a decision (``needs_input``), reported a capability
        # stop or a transient failure AFTER naming a PR came back from the
        # unblock still guarded, and the answer the human unblocked it with
        # reached no worker for the whole window (measured: ``blocked`` ->
        # ``ready`` + ``active_pr`` on needs_input/transient/capability). The
        # block KIND is not the discriminator — the same shape appears one kind
        # over — and an automatic re-queue (crash/reclaim/timeout) is not in
        # this set: re-spawning the worker that already opened the PR is the
        # duplicate risk the guard exists for (#111910).
        if any(_rows_since(
                conn, "task_events", task_id, newest_own,
                "AND kind = 'unblocked'", strict=True)):
            return None
        # Exception 4 — a blocked author promoted back to ready. The worker
        # parked itself and named the PR it will come back to, so a resume is
        # not a duplicate implementation. ``recompute_ready`` writes
        # ``promoted``; an operator promote writes ``promoted_manual``. Neither
        # is a crash or a reclaim. The latest run must have ended ``blocked``:
        # a crashed or reclaimed author has a different outcome and stays
        # guarded, which is the duplicate-PR case this guard exists for.
        if latest_outcome == "blocked" and any(_rows_since(
                conn, "task_events", task_id, newest_own,
                "AND kind IN ('promoted', 'promoted_manual')", strict=True)):
            return None
        return "active_pr"

    return None


# Comment authors that carry no identity of their own: a worker running without a
# profile pin posts as ``worker`` (``tools.kanban_tools._persisted_identity``). For
# those the card's own run window decides.
_GUARD_ANON_AUTHORS = frozenset({"", "worker", "unknown"})

# Authors that act FOR someone else on purpose: an operator note (the CLI writes
# ``operator``), or an app/system write. A PR URL they post names what must be
# worked, not what this worker opened — on a CONDUCTOR card (gate, review, merge)
# that is the subject of the work, so the note must not park the card. On an
# IMPLEMENTATION card the same note is the duplicate-PR risk this guard exists
# for, so the exemption follows the card's LANE, not the author alone
# (``_task_publishes_pr``).
_GUARD_FOREIGN_AUTHORS = frozenset({"operator", "hermes", "system", "hermes-system"})


def _task_publishes_pr(conn: sqlite3.Connection, task_id: str, row: sqlite3.Row) -> bool:
    """Whether ``task_id`` is implementer work that can open a PR (the PR-bearing lane).

    ``completion_contract`` is the card's own declaration: an unset/empty value
    stays PR-bearing for compatibility with legacy cards (fail closed); anything
    other than exactly ``local-only`` (a repo slug or a PR URL) is PR-bearing.
    ``local-only`` is the report/conductor exemption — unless one of the card's
    runs actually recorded ``published_pr``, which makes it implementer work
    whatever it declared.

    A stored ``local-only`` alone is not proof of the declaration:
    ``validate_contract`` folds an *omitted* contract into the same value, so the
    exemption also requires the ``created`` event to record ``local-only`` as the
    raw creation argument (``kanban_pr_acceptance.contract_and_declaration``).
    Every other ``local-only`` row — legacy cards created before the argument was
    recorded, a missing or unparseable payload — fails closed to guarded.

    Same rule as ``kanban_pr_guard._task_publishes_pr`` in #145849, kept here
    until that PR lands; whoever merges second keeps one copy and imports it.
    """
    contract = (_kb._lossy_text(row["completion_contract"]) or "").strip()
    if not contract or contract != "local-only":
        return True
    for run in conn.execute(
        "SELECT metadata FROM task_runs WHERE task_id = ?", (task_id,),
    ):
        if _kb._json_dict(run["metadata"]).get("published_pr"):
            return True
    created = conn.execute(
        "SELECT payload FROM task_events WHERE task_id = ? AND kind = 'created' "
        "ORDER BY id LIMIT 1",
        (task_id,),
    ).fetchone()
    if created is not None and _kb._json_dict(created["payload"]).get(
        "completion_contract"
    ) == "local-only":
        return False
    return True


def _same_profile(a: Any, b: Any) -> bool:
    """True when two board names are the same profile (case/alias insensitive)."""
    a = (_kb._lossy_text(a) or "").strip()
    b = (_kb._lossy_text(b) or "").strip()
    if not a or not b:
        return False
    if a.casefold() == b.casefold():
        return True
    try:
        from hermes_cli.profiles import normalize_profile_name
        return normalize_profile_name(a) == normalize_profile_name(b)
    except Exception:
        return False


def _guard_worker_owner(conn: sqlite3.Connection, task_id: str, assignee: Any) -> str:
    """The profile an ``active_pr`` comment is attributed to: the card's own worker.

    The current assignee; when the card is UNASSIGNED, the last profile that owned
    it. ``create_task`` records the assignee in the ``created`` event
    (``kanban_db.create_task``) and an unassign writes
    ``{'assignee': None, 'from': <previous owner>}`` (``kanban_db.assign_task``),
    so neither an unassign nor a card that was never re-assigned lifts the guard
    for the implementer that opened the PR.
    """
    owner = (_kb._lossy_text(assignee) or "").strip()
    if owner:
        return owner
    for row in conn.execute(
            "SELECT payload FROM task_events WHERE task_id = ? "
            "AND kind IN ('assigned', 'created') "
            "ORDER BY created_at DESC, id DESC LIMIT 20", (task_id,)):
        data = _kb._json_or(row["payload"], {})
        if not isinstance(data, dict):
            continue
        # ``assignee`` for an assign/create; ``from`` for an unassign.
        for key in ("assignee", "from"):
            prev = (_kb._lossy_text(data.get(key)) or "").strip()
            if prev:
                return prev
    return ""


def _comment_inside_own_run(conn: sqlite3.Connection, task_id: str, assignee: str, ts: int) -> bool:
    """True when ``ts`` falls inside a run of this card by ``assignee``."""
    if not assignee:
        return False
    for run in conn.execute(
            "SELECT profile, started_at, ended_at FROM task_runs WHERE task_id = ?", (task_id,)):
        if not _same_profile(run["profile"], assignee):
            continue
        start = _kb._to_epoch(run["started_at"])
        if start is None or ts < start:
            continue
        end = _kb._to_epoch(run["ended_at"])
        if end is None or ts <= end:  # NULL end = still running
            return True
    return False


def _comment_is_own_worker(conn: sqlite3.Connection, task_id: str, assignee: str,
                           author: Any, stamp: Any, *, publishes_pr: bool = True) -> bool:
    """True only when a PR-URL comment can be attributed to ``task_id``'s own worker.

    ``active_pr`` exists to stop the worker that ALREADY opened a PR from being
    re-spawned into a duplicate PR. On a conductor card (gate, review, merge) the
    PR URL is the subject of the work and is normally posted by OTHER profiles —
    the builder handing its new SHA back, an operator, the reviewer — sometimes
    while the card's own worker is running. Those comments say nothing about this
    worker having opened a PR, so they must not park the card for the window.

    Counts as the worker's own when

    * the comment's ``author`` is the card's assignee, or
    * the comment carries no identity of its own (``worker``, blank, ``unknown``
      — ``_GUARD_ANON_AUTHORS``) and lands inside one of the card's own runs for
      that assignee, or
    * nothing is readable at all (anonymous author AND an unreadable timestamp):
      fail closed, exactly like the rest of the window.

    A DIFFERENT named profile never counts — a builder comment is not the
    worker's own even inside the worker's run.

    An operator or app comment (``operator``, ``hermes``, ``system`` —
    ``_GUARD_FOREIGN_AUTHORS``) acts for someone else on purpose: on a card that
    cannot publish a PR (``publishes_pr=False``: the declared report/conductor
    lane) it names the SUBJECT of the work and never counts. On a PR-bearing
    card the same note is the duplicate-PR risk the step exists for — a builder
    that crashed before recording ``published_pr``, with the only link to its
    OPEN PR in an operator note — so it counts and the card stays guarded
    (fail closed, #146075 review).
    """
    owner = (_kb._lossy_text(assignee) or "").strip()
    who = (_kb._lossy_text(author) or "").strip()
    if _same_profile(who, owner):
        return True
    if who.casefold() in _GUARD_FOREIGN_AUTHORS:
        return publishes_pr
    if who.casefold() not in _GUARD_ANON_AUTHORS:
        return False
    ts = _kb._to_epoch(stamp)
    if ts is None:
        return True
    return _comment_inside_own_run(conn, task_id, owner, ts)


_GUARD_TIME_COLS = {"task_runs": "ended_at", "task_events": "created_at", "task_comments": "created_at"}

# Failing outcomes whose ``_record_task_failure`` path stamps ``last_failure_error`` together
# with closing the run: when such a run carries no text of its own, the stamp stands in for it.
_STAMPING_OUTCOMES = frozenset({"spawn_failed", "timed_out", "gave_up"})


def _blocker_evidence(stamp: Any, latest_run: Optional[sqlite3.Row]) -> Optional[str]:
    """Text that may still claim a quota/auth blocker, or None.

    None while the stamp is cleared (the operator's retry latch). Otherwise the latest ended run's
    own ``error``; the stamp stands in when there is no ended run at all (boards migrated from
    ``last_spawn_error``) or the latest run is a stamping failure that recorded no text."""
    if stamp is None:
        return None
    if latest_run is None:
        return _kb._lossy_text(stamp)
    if latest_run["error"] is not None:
        return _kb._lossy_text(latest_run["error"])
    return _kb._lossy_text(stamp) if latest_run["outcome"] in _STAMPING_OUTCOMES else None


def _rows_since(conn: sqlite3.Connection, table: str, task_id: str, since: int, where: str = "", *,
                cols: str = "", strict: bool = False, unreadable: Optional[int] = None) -> Iterator[tuple[int, Any]]:
    """``(epoch, row)`` for ``task_id``'s ``table`` rows timed at/after ``since`` (after, if ``strict``).
    SQLite sorts TEXT above every INTEGER, so the indexed range also returns every text stamp (written
    outside the mutators, #97455); those are decided on their parsed epoch. An unreadable time is
    dropped (never guards or lifts) unless the caller substitutes ``unreadable``."""
    col = _GUARD_TIME_COLS[table]
    sql = f"SELECT {col}{cols} FROM {table} WHERE task_id = ? {where} AND {col} {'>' if strict else '>='} ?"
    for row in conn.execute(sql, (task_id, since)):
        t = _kb._to_epoch(row[0])
        t = unreadable if t is None else t
        if t is not None and (t > since if strict else t >= since):
            yield t, row


def _is_handoff_event(kind: str, payload: Optional[str]) -> bool:
    """Only an ``assigned`` event that moves the card to a DIFFERENT profile is
    a handoff. A no-op re-assign (dev→dev via CLI/dashboard/``reassign
    --reclaim``), an unassign, or the dispatcher's own
    ``kanban.default_assignee`` write would otherwise lift ``active_pr`` for
    the very implementer that opened the PR. Events without ``from`` (written
    before it was recorded) are not trusted as handoffs — fail closed."""
    if kind != "assigned":
        return True
    data = _kb._json_or(payload, {})
    if not isinstance(data, dict) or data.get("source") == "kanban.default_assignee":
        return False
    to = data.get("assignee")
    return bool(to) and "from" in data and data["from"] != to


from hermes_cli import kanban_db as _kb
