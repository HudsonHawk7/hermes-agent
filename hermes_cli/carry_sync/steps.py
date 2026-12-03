"""One function per step of the upstream sync, and the table that names them.

A step reads and writes the run's facts, and returns what it did. A step that ends the run
(nothing to merge, conflicts someone has to resolve, a push) names the state the run ends in.
A step that cannot do its job raises, and the run ends as ``failed`` with that message.

The sync branch lives in its own worktree. It is ``clean`` while it holds carry's tip plus merges
that needed nobody; a merge a person or a recorded resolution finished makes it not clean, and
that decides where the result may be pushed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from hermes_cli._subprocess_compat import bounded_probe_run, kill_process_tree, windows_hide_flags
from hermes_cli.carry_sync.gitrun import MERGE_TIMEOUT, NETWORK_TIMEOUT, Git
from hermes_cli.carry_sync.workflow import STEP_NAMES, Ref, VerifyCommand, Workflow

RUNS_FOLDER = "runs"
CARD_TIMEOUT = 180.0
# Recorded resolutions are replayed, and new ones recorded, without changing the repo's config.
_RERERE = ("-c", "rerere.enabled=true", "-c", "rerere.autoUpdate=true")
_PLAIN_PATHS = ("-c", "core.quotePath=false")
_MARKERS = (b"<<<<<<< ", b">>>>>>> ")


class SyncError(Exception):
    """A step could not do its job. The run ends as ``failed`` with this message."""


@dataclass(frozen=True)
class StepResult:
    detail: str
    final: str | None = None


@dataclass
class Run:
    wf: Workflow
    git: Git
    now: float
    stamp: str
    # The head an earlier run merged with nobody's help and could not publish (a failed check or push).
    clean_head: str | None = None
    # The last head an earlier run pushed for review.
    review_head: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    prepared: bool = False
    merged: bool = False
    verified: bool = False
    clean: bool = False


def _need(run: Run, ready: bool, step: str, wanted_by: str) -> None:
    if not ready:
        raise SyncError(f"{wanted_by} needs {step} before it. Fix the steps list in {run.wf.path}")


def fetch(run: Run) -> StepResult:
    wf = run.wf
    for ref in (wf.upstream, wf.carry):
        run.git.out(
            wf.repo, "fetch", "--no-tags", ref.remote, f"+refs/heads/{ref.branch}:{ref.tracking}",
            timeout=NETWORK_TIMEOUT, network=True)
    return StepResult(f"fetched {wf.upstream.name} and {wf.carry.name}")


def measure(run: Run) -> StepResult:
    wf, git = run.wf, run.git
    upstream = git.sha(wf.repo, wf.upstream.tracking)
    carry = git.sha(wf.repo, wf.carry.tracking)
    behind = int(git.out(wf.repo, "rev-list", "--count", f"{carry}..{upstream}"))
    ahead = int(git.out(wf.repo, "rev-list", "--count", f"{upstream}..{carry}"))
    days = 0.0
    if behind:
        # The oldest change upstream landed that carry still lacks: how long we have been behind.
        landed = git.lines(wf.repo, "log", "--first-parent", "--format=%ct", f"{carry}..{upstream}")
        days = max(0.0, (run.now - int(landed[-1])) / 86400) if landed else 0.0
    run.facts.update(
        upstream_sha=upstream, carry_sha=carry, behind=behind, ahead=ahead, behind_days=round(days, 2))
    if behind == 0:
        return StepResult(f"{wf.carry.name} has everything {wf.upstream.name} has", final="current")
    return StepResult(f"{behind} behind and {ahead} ahead; the oldest missing change is {days:.1f} days old")


def _low_disk(wf: Workflow) -> str | None:
    anchor = wf.worktree if wf.worktree.exists() else wf.worktree.parent
    free = shutil.disk_usage(anchor).free / 2**30
    if free >= wf.min_free_gb:
        return None
    return f"{free:.1f} GB free at {anchor}, below the {wf.min_free_gb:g} GB floor; nothing was touched"


def _ensure_worktree(run: Run) -> None:
    wf, git, tree = run.wf, run.git, run.wf.worktree
    if not tree.exists():
        git.out(wf.repo, "worktree", "prune")
        if git.has(wf.repo, f"refs/heads/{wf.sync_branch}"):
            git.out(wf.repo, "worktree", "add", str(tree), wf.sync_branch, timeout=MERGE_TIMEOUT)
        else:
            git.out(
                wf.repo, "worktree", "add", "-b", wf.sync_branch, str(tree), run.facts["carry_sha"],
                timeout=MERGE_TIMEOUT)
        return
    branch = git.run(tree, "symbolic-ref", "--short", "-q", "HEAD")
    shared = git.run(tree, "rev-parse", "--path-format=absolute", "--git-common-dir")
    ours = git.out(wf.repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if (branch.returncode != 0 or branch.stdout.strip() != wf.sync_branch
            or shared.returncode != 0 or not os.path.samefile(shared.stdout.strip(), ours)):
        raise SyncError(f"{tree} exists but is not this repo's worktree on {wf.sync_branch}. Refusing to use it")


def _unresolved(run: Run) -> list[str]:
    return run.git.lines(run.wf.worktree, *_PLAIN_PATHS, "diff", "--name-only", "--diff-filter=U")


def _listed_conflicts(run: Run) -> list[str]:
    """Every path git named as conflicted when the merge stopped, resolved since or not."""
    where = run.git.out(run.wf.worktree, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_MSG")
    try:
        text = Path(where).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    _, found, tail = text.replace("\r\n", "\n").partition("Conflicts:\n")
    if not found:
        return []
    paths = []
    for line in tail.splitlines():
        entry = re.match(r"#?\t(.+)", line)
        if entry is None:
            break
        paths.append(entry.group(1).strip())
    return paths


def _with_markers(tree: Path, paths: list[str]) -> list[str]:
    marked = []
    for name in paths:
        try:
            lines = (tree / name).read_bytes().splitlines()
        except OSError:
            continue  # resolved by deleting the file
        if any(line.startswith(_MARKERS) for line in lines):
            marked.append(name)
    return marked


def _finish_held_merge(run: Run) -> StepResult:
    """A merge an earlier run left for someone. Commit it once nothing is left to resolve."""
    git, tree = run.git, run.wf.worktree
    # Without git's list (someone rewrote the message), every file the merge changes is checked.
    listed = _listed_conflicts(run) or git.lines(tree, *_PLAIN_PATHS, "diff", "--cached", "--name-only", "HEAD")
    waiting = _unresolved(run)
    what = "still need a manual merge"
    if not waiting:
        waiting, what = _with_markers(tree, listed), "still hold conflict markers"
    if waiting:
        run.facts.update(conflicts=waiting, merge_head=git.sha(tree, "MERGE_HEAD"))
        return StepResult(f"{len(waiting)} files {what} in {tree}", final="conflicts")
    git.out(tree, *_RERERE, "commit", "--no-edit", "--cleanup=strip", timeout=MERGE_TIMEOUT)
    run.clean, run.prepared = False, True
    return StepResult(f"committed the merge someone resolved ({len(listed)} files had conflicts)")


def prepare(run: Run) -> StepResult:
    _need(run, "carry_sha" in run.facts, "measure", "prepare")
    wf, git, tree = run.wf, run.git, run.wf.worktree
    low = _low_disk(wf)
    if low:
        return StepResult(low, final="held")
    _ensure_worktree(run)
    if git.has(tree, "MERGE_HEAD"):
        return _finish_held_merge(run)
    dirty = git.lines(tree, "status", "--porcelain")
    if dirty:
        return StepResult(
            f"{tree} has {len(dirty)} uncommitted paths that are not a merge; left alone", final="held")
    head, carry = git.sha(tree, "HEAD"), run.facts["carry_sha"]
    if head != carry and git.is_ancestor(tree, head, carry):
        git.out(tree, "merge", "--ff-only", carry, timeout=MERGE_TIMEOUT)
        head = carry
    run.prepared = True
    if head == carry:
        run.clean = True
        return StepResult(f"{wf.sync_branch} starts at the tip of {wf.carry.name}")
    if head == run.clean_head:
        run.clean = True
        return StepResult(f"{wf.sync_branch} holds an earlier merge that needed nobody and was not published")
    if _under_review(run, head):
        return StepResult(f"{wf.sync_branch} holds a merge someone resolved, still open for review")
    # Carry already in the branch means someone merged it on purpose (a resolution under review), so
    # an equal tree is their call to make; carry missing from it is the squash-merged case.
    if not git.is_ancestor(tree, carry, head) and _adds_nothing(run, head, carry):
        # Carry already has every file as this branch has it (its review was squash-merged, say).
        # Merging carry in changes no file on carry and brings upstream's history back with it.
        run.clean = True
        return StepResult(f"{wf.sync_branch} holds history {wf.carry.name} lacks but no change it lacks")
    return StepResult(f"{wf.sync_branch} holds work that is not on {wf.carry.name} yet")


def _under_review(run: Run, head: str) -> bool:
    """The branch holds a head the sync pushed for review, and that review branch still exists.

    Merging or closing a review deletes its branch; until then no resolution counts as approved,
    however carry has moved since.
    """
    wf, git = run.wf, run.git
    if not run.review_head or not git.is_ancestor(wf.worktree, run.review_head, head):
        return False
    listed = git.out(wf.repo, "ls-remote", "--heads", wf.carry.remote, f"refs/heads/{wf.sync_branch}",
                     timeout=NETWORK_TIMEOUT, network=True)
    return bool(listed)


def _adds_nothing(run: Run, head: str, carry: str) -> bool:
    """Merging *head* into *carry* would leave carry's tree as it is."""
    proc = run.git.run(run.wf.worktree, "merge-tree", "--write-tree", "--no-messages", carry, head,
                       timeout=MERGE_TIMEOUT)
    if proc.returncode != 0:
        return False
    merged = (proc.stdout or "").split("\n", 1)[0].strip()
    return merged == run.git.out(run.wf.worktree, "rev-parse", f"{carry}^{{tree}}")


def _card_body(run: Run, ref: Ref, files: list[str]) -> str:
    wf = run.wf
    listed = "\n".join(f"- {name}" for name in files)
    return (
        f"Intent: bring {wf.carry.name} up to date with {wf.upstream.name}. The sync merged {ref.name}"
        f" by itself and stopped on {len(files)} files it could not merge without judgment.\n\n"
        f"Where: {wf.worktree} (branch {wf.sync_branch}), left in the middle of the merge."
        " Work only there.\n\n"
        f"Files to resolve:\n{listed}\n\n"
        "Done when: every file above is resolved and staged with git add, no conflict markers are"
        " left, and `hermes carry sync run` reports awaiting_review. That run commits the merge,"
        f" runs the checks and pushes {wf.carry.remote}/{wf.sync_branch} for review."
        f" Do not push to {wf.carry.branch}.\n"
    )


def card_argv(wf: Workflow, title: str, body: Path, key: str) -> list[str]:
    """The ``hermes kanban create`` call for a conflict card; ``wf.card`` must be set."""
    from hermes_cli._launchers import runtime_command
    from pm.paths import install_root

    card = wf.card
    if card is None:
        raise SyncError("the workflow names no card")
    return runtime_command(install_root(), (
        "kanban", "create", title, "--body-file", str(body), "--assignee", card.assignee,
        "--workspace", f"dir:{wf.worktree}", "--idempotency-key", key, "--created-by", "carry-sync",
        "--model", card.model, "--provider", card.provider, "--json"))


def _open_card(run: Run, ref: Ref, sha: str, files: list[str]) -> str:
    wf = run.wf
    if wf.card is None:
        return ""
    body = wf.state_dir / RUNS_FOLDER / f"{run.stamp}-card.md"
    body.parent.mkdir(parents=True, exist_ok=True)
    body.write_text(_card_body(run, ref, files), encoding="utf-8")
    title = f"Resolve {len(files)} conflicts merging {ref.name} into {wf.carry.branch}"
    argv = card_argv(wf, title, body, f"carry-sync:{sha[:12]}")
    try:
        proc = bounded_probe_run(argv, timeout=CARD_TIMEOUT, raise_on_spawn_failure=True)
    except OSError as exc:
        run.facts["card"] = {"ok": False, "output": str(exc)}
        return "; the kanban card could not be opened"
    if proc is None:
        run.facts["card"] = {"ok": False, "output": f"kanban create did not finish in {CARD_TIMEOUT:.0f}s"}
        return "; the kanban card could not be opened"
    opened = proc.returncode == 0
    run.facts["card"] = {"ok": opened, "output": (proc.stdout or proc.stderr or "").strip()[-400:]}
    return "; a kanban card names them" if opened else "; the kanban card could not be opened"


def _merge_ref(run: Run, ref: Ref, sha: str, into: str) -> StepResult | None:
    """Merge one ref into the sync branch. A result means the run stops here on conflicts."""
    git, tree = run.git, run.wf.worktree
    day = datetime.fromtimestamp(run.now, UTC).strftime("%Y-%m-%d")
    message = f"Merge {ref.name} ({sha[:12]}) into {into}: upstream sync {day}"
    proc = git.run(tree, *_RERERE, "merge", "--no-ff", "--no-edit", "-m", message, sha, timeout=MERGE_TIMEOUT)
    if proc.returncode == 0:
        return None
    if not git.has(tree, "MERGE_HEAD"):
        said = (proc.stderr or proc.stdout or "").strip()[-600:]
        raise SyncError(f"merging {ref.name} into {into} failed before it started. {said}")
    run.clean = False
    run.facts["clean_head"] = None
    waiting = _unresolved(run)
    run.facts["rerere_resolved"] = sorted(set(_listed_conflicts(run)) - set(waiting))
    if waiting:
        run.facts.update(conflicts=waiting, merge_head=sha)
        note = _open_card(run, ref, sha, waiting)
        return StepResult(f"{len(waiting)} files need a manual merge in {tree}{note}", final="conflicts")
    git.out(tree, *_RERERE, "commit", "--no-edit", "--cleanup=strip", timeout=MERGE_TIMEOUT)
    return None


def merge(run: Run) -> StepResult:
    _need(run, run.prepared, "prepare", "merge")
    wf, git, tree = run.wf, run.git, run.wf.worktree
    # Carry first: a sync branch that holds a merge under review still has to take what landed
    # on carry since, or its review branch could never be merged back.
    targets = (
        (wf.carry, run.facts["carry_sha"], wf.sync_branch),
        (wf.upstream, run.facts["upstream_sha"], wf.carry.branch),
    )
    done = []
    for ref, sha, into in targets:
        if git.is_ancestor(tree, sha, "HEAD"):
            continue
        stopped = _merge_ref(run, ref, sha, into)
        if stopped is not None:
            return stopped
        done.append(ref.name)
    run.merged = True
    # Remembered, so a later run can still publish this head to carry if verify or the push fails now.
    run.facts["clean_head"] = git.sha(tree, "HEAD") if run.clean else None
    return StepResult(f"merged {' and '.join(done)}" if done else "nothing left to merge")


def _syntax_errors(run: Run) -> tuple[list[str], int]:
    """Carried Python files (ours differs from upstream's) that no longer compile, and how many were read."""
    tree = run.wf.worktree
    names = run.git.lines(
        tree, *_PLAIN_PATHS, "diff", "--name-only", "--diff-filter=AM", run.facts["upstream_sha"], "HEAD",
        "--", "*.py")
    broken = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for name in names:
            try:
                compile((tree / name).read_bytes(), name, "exec", dont_inherit=True)
            except SyntaxError as exc:
                broken.append(f"{name}:{exc.lineno}: {exc.msg}")
            except ValueError as exc:
                broken.append(f"{name}: {exc}")
    return broken, len(names)


def _run_command(run: Run, command: VerifyCommand) -> None:
    wf = run.wf
    slug = re.sub(r"[^A-Za-z0-9]+", "-", command.name).strip("-") or "command"
    log = wf.state_dir / RUNS_FOLDER / f"{run.stamp}-{slug}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    # health: allow PS-P05 -- the sync is install-wide, not a profile's; the command is the checkout's own check
    env = {**os.environ, **command.env}
    with log.open("wb") as sink:
        try:
            proc = subprocess.Popen(
                list(command.argv), cwd=wf.worktree, env=env, stdin=subprocess.DEVNULL, stdout=sink,
                stderr=subprocess.STDOUT, creationflags=windows_hide_flags())
        except OSError as exc:
            raise SyncError(f"verify command {command.name!r} could not start: {exc}") from exc
        try:
            code = proc.wait(timeout=command.timeout_seconds)
        except subprocess.TimeoutExpired:
            kill_process_tree(proc)
            proc.wait(timeout=60)
            raise SyncError(
                f"verify command {command.name!r} ran past {command.timeout_seconds:.0f}s and was stopped."
                f" Log: {log}") from None
    if code != 0:
        raise SyncError(f"verify command {command.name!r} exited {code}. Log: {log}")


def verify(run: Run) -> StepResult:
    _need(run, run.merged, "merge", "verify")
    wf = run.wf
    checks = []
    if wf.compile_python:
        broken, count = _syntax_errors(run)
        if broken:
            shown = "; ".join(broken[:10])
            raise SyncError(f"{len(broken)} carried Python files do not compile after the merge: {shown}")
        checks.append(f"{count} carried Python files compile")
    for command in wf.verify_commands:
        _run_command(run, command)
        checks.append(f"{command.name} passed")
    run.verified = True
    return StepResult(", ".join(checks) if checks else "no checks are configured")


def _push(run: Run, head: str, branch: str) -> str:
    wf = run.wf
    run.git.out(
        wf.worktree, "push", wf.carry.remote, f"{head}:refs/heads/{branch}",
        timeout=NETWORK_TIMEOUT, network=True)
    run.facts["published_ref"] = f"{wf.carry.remote}/{branch}"
    return run.facts["published_ref"]


def _push_carry(run: Run, head: str) -> StepResult:
    where = _push(run, head, run.wf.carry.branch)
    run.facts.update(behind=0, behind_days=0.0, carry_sha=head)
    return StepResult(f"pushed {head[:12]} to {where}", final="published")


def _push_branch(run: Run, head: str) -> StepResult:
    where = _push(run, head, run.wf.sync_branch)
    run.facts["review_head"] = head
    return StepResult(f"pushed {head[:12]} to {where} for review", final="awaiting_review")


def _push_nothing(run: Run, head: str) -> StepResult:
    return StepResult(f"{head[:12]} stays local in {run.wf.worktree}", final="merged")


_PUBLISHERS: dict[str, Callable[[Run, str], StepResult]] = {
    "push_carry": _push_carry,
    "push_branch": _push_branch,
    "none": _push_nothing,
}


def publish(run: Run) -> StepResult:
    _need(run, run.merged, "merge", "publish")
    wf = run.wf
    head = run.git.sha(wf.worktree, "HEAD")
    run.facts["head_sha"] = head
    action = wf.publish_clean if run.clean else wf.publish_resolved
    if action == "push_carry":
        _need(run, run.verified, "verify", "publishing to carry")
    return _PUBLISHERS[action](run, head)


STEPS: dict[str, Callable[[Run], StepResult]] = dict(
    zip(STEP_NAMES, (fetch, measure, prepare, merge, verify, publish), strict=True))
