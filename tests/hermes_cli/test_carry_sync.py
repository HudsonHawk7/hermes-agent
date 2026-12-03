"""The upstream sync merges what needs nobody, holds what needs someone, and never fails silently.

Every test runs the real steps against real git repositories: a bare "upstream", a bare "origin"
that holds the carry branch, and the checkout the sync works in.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
import pytest

from hermes_cli import kanban as kc
from hermes_cli import kanban_db as kb
from hermes_cli._launchers import runtime_command
from hermes_cli.auth import _file_lock
from hermes_cli.carry_merge import build_carry_parser
from hermes_cli.carry_sync import cli, kick
from hermes_cli.carry_sync.runner import LOCK_FILE, read_status, run_sync
from hermes_cli.carry_sync.workflow import STEP_NAMES, Workflow, WorkflowError, load_workflow
from pm.paths import install_root
from tests.waiting import wait_until

SHARED = "line one\nline two\nline three\n"
# Valid on carry (the last line sits inside the block) and valid upstream once the block is
# removed, but the two changes merge without a conflict into a file that does not compile.
OURS_PY = "if True:\n    x = 1\n# one\n# two\n# three\n# four\ny = 2\n"
OURS_PY_ON_CARRY = OURS_PY.replace("\ny = 2\n", "\n    y = 2\n")
OURS_PY_UPSTREAM_REWRITE = OURS_PY.replace("if True:\n    x = 1\n", "x = 1\n")


def _git(where: Path, *args: str, env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(
        ["git", "-C", str(where), *args], capture_output=True, text=True, check=False, env=env, timeout=120)
    assert proc.returncode == 0, f"git {' '.join(args)}: {proc.stderr}"
    return proc.stdout.strip()


def _bare(path: Path, branch: str) -> Path:
    subprocess.run(["git", "init", "--bare", "-b", branch, str(path)], check=True, capture_output=True, timeout=60)
    return path


def _clone(source: Path, target: Path) -> Path:
    subprocess.run(
        ["git", "clone", "-c", "core.autocrlf=false", str(source), str(target)],
        check=True, capture_output=True, timeout=120)
    _git(target, "config", "user.email", "sync@example.com")
    _git(target, "config", "user.name", "sync")
    return target


def _commit(repo: Path, files: dict[str, str], message: str, *, days_ago: float = 0) -> str:
    for name, text in files.items():
        (repo / name).write_text(text, encoding="utf-8", newline="\n")
        _git(repo, "add", name)
    env = None
    if days_ago:
        when = f"{int(time.time() - days_ago * 86400)} +0000"
        env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    _git(repo, "commit", "-m", message, env=env)
    return _git(repo, "rev-parse", "HEAD")


@dataclass
class World:
    root: Path
    origin: Path
    dev: Path
    author: Path
    lander: Path
    state: Path

    @property
    def tree(self) -> Path:
        return self.root / "sync-tree"

    def land_upstream(self, files: dict[str, str], *, days_ago: float = 0) -> str:
        sha = _commit(self.author, files, "upstream change", days_ago=days_ago)
        _git(self.author, "push", "origin", "main")
        return sha

    def land_carry(self, files: dict[str, str]) -> str:
        _git(self.lander, "pull", "--ff-only", "origin", "force/carry")
        sha = _commit(self.lander, files, "carry change")
        _git(self.lander, "push", "origin", "force/carry")
        return sha

    def conflicting_upstream_change(self, *, days_ago: float = 0) -> str:
        return self.land_upstream({"shared.txt": SHARED.replace("line two", "line two (theirs)")}, days_ago=days_ago)

    def resolve(self) -> None:
        (self.tree / "shared.txt").write_text("line one\nline two (both)\nline three\n", encoding="utf-8", newline="\n")
        _git(self.tree, "add", "shared.txt")

    def origin_sha(self, branch: str) -> str:
        return _git(self.origin, "rev-parse", f"refs/heads/{branch}")

    def origin_has(self, branch: str, sha: str) -> bool:
        proc = subprocess.run(
            ["git", "-C", str(self.origin), "merge-base", "--is-ancestor", sha, f"refs/heads/{branch}"],
            capture_output=True, check=False, timeout=60)
        return proc.returncode == 0

    def workflow(self, **changes: object) -> Workflow:
        data: dict[str, object] = {
            "version": 1,
            "repo": self.dev.as_posix(),
            "upstream": "nous/main",
            "carry": "origin/force/carry",
            "worktree": self.tree.as_posix(),
            "start_delay_seconds": 0,
            "min_free_gb": 0,
            "publish": {"clean": "push_carry", "resolved": "push_branch"},
        }
        data.update(changes)
        path = self.state / "workflow.yaml"
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return load_workflow(path)


@pytest.fixture
def world(tmp_path: Path) -> World:
    upstream = _bare(tmp_path / "upstream.git", "main")
    origin = _bare(tmp_path / "origin.git", "force/carry")
    author = _clone(upstream, tmp_path / "author")
    _git(author, "symbolic-ref", "HEAD", "refs/heads/main")
    _commit(author, {"shared.txt": SHARED, "ours.py": OURS_PY, "theirs.py": "value = 1\n"}, "base")
    _git(author, "push", "origin", "main")
    lander = _clone(upstream, tmp_path / "lander")
    _git(lander, "checkout", "-b", "force/carry")
    _git(lander, "remote", "set-url", "origin", str(origin))
    ours = {"ours.py": OURS_PY_ON_CARRY, "carried.txt": "ours\n", "shared.txt": SHARED.replace("line two", "line two (ours)")}
    _commit(lander, ours, "carry: our changes")
    _git(lander, "push", "origin", "force/carry")
    dev = _clone(origin, tmp_path / "dev")
    _git(dev, "remote", "add", "nous", str(upstream))
    state = tmp_path / "state"
    state.mkdir()
    return World(root=tmp_path, origin=origin, dev=dev, author=author, lander=lander, state=state)


def test_start_without_a_workflow_file_spawns_nothing(monkeypatch):
    spawned: list[list[str]] = []
    monkeypatch.setattr("hermes_cli.default_plugins._popen_detached", spawned.append)
    assert kick.kick_on_start() is False
    assert spawned == []
    assert not kick.default_workflow_path().parent.exists()


def test_start_runs_the_sync_in_a_detached_child_then_holds(world, monkeypatch):
    monkeypatch.setenv("HERMES_RUNTIME_DIR", str(world.root / "empty-store"))
    world.state = kick.default_workflow_path().parent
    world.state.mkdir(parents=True)
    upstream = world.land_upstream({"theirs.py": "value = 2\n"})
    world.workflow(start_delay_seconds=10)  # the child is still waiting when the start reads status
    # A real start of Hermes, with any command: the start itself is what kicks the sync.
    started = subprocess.run(
        runtime_command(install_root(), ("carry", "sync", "status", "--json")),
        capture_output=True, text=True, encoding="utf-8", check=False, timeout=180)
    assert started.returncode == 0, started.stderr
    assert '"never_ran"' in started.stdout
    assert kick.kick_on_start() is False  # a burst of starts spawns one child
    status = wait_until(
        lambda: read_status(world.state), timeout=180, what="the detached child to write status.json")
    assert status["state"] == "published", status
    assert world.origin_has("force/carry", upstream)
    assert kick.kick_on_start() is False  # the next check is hours away


def test_merge_that_needs_nobody_is_checked_and_pushed_to_carry(world):
    mark = world.root / "checked.txt"
    upstream = world.land_upstream({"theirs.py": "value = 2\n"})
    check = {"name": "leave a mark", "argv": [sys.executable, "-c", f"open({str(mark)!r}, 'w').write('ok')"]}
    wf = world.workflow(verify={"commands": [check]})
    status = run_sync(wf)
    assert status["state"] == "published", status
    assert world.origin_has("force/carry", upstream)
    assert (world.tree / "carried.txt").read_text(encoding="utf-8") == "ours\n"
    assert mark.read_text(encoding="utf-8") == "ok"
    assert [step["name"] for step in status["steps"]] == list(STEP_NAMES)
    assert all(step["ok"] for step in status["steps"])
    assert status["behind"] == 0 and status["alarm"] is None
    assert kick.read_next_check(world.state) > time.time() + 3600
    assert run_sync(wf)["state"] == "current"


def test_conflict_is_held_for_someone_with_the_exact_files(world):
    before = world.origin_sha("force/carry")
    world.conflicting_upstream_change(days_ago=3)
    wf = world.workflow()
    status = run_sync(wf)
    assert status["state"] == "conflicts", status
    assert status["conflicts"] == ["shared.txt"]
    assert "1 commits (3.0 days) behind nous/main: 1 files need a manual merge" in status["alarm"]
    assert world.origin_sha("force/carry") == before
    assert _git(world.origin, "branch", "--list", "sync/upstream") == ""
    again = run_sync(wf)  # a later start neither repeats the merge nor loses the held one
    assert again["state"] == "conflicts" and again["conflicts"] == ["shared.txt"]
    assert cli.main(["run", "--workflow", str(wf.path)]) == 2


def test_merge_someone_resolved_goes_to_review_never_straight_to_carry(world):
    before = world.origin_sha("force/carry")
    upstream = world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    world.resolve()
    status = run_sync(wf)
    assert status["state"] == "awaiting_review", status
    assert status["published_ref"] == "origin/sync/upstream"
    assert world.origin_has("sync/upstream", upstream)
    assert world.origin_sha("force/carry") == before
    # The review lands. The next change that needs nobody is pushed with no review again.
    _git(world.origin, "update-ref", "refs/heads/force/carry", world.origin_sha("sync/upstream"))
    later = world.land_upstream({"theirs.py": "value = 3\n"})
    status = run_sync(wf)
    assert status["state"] == "published", status
    assert world.origin_has("force/carry", later)


def test_staged_file_that_still_holds_markers_is_not_committed(world):
    world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    _git(world.tree, "add", "shared.txt")
    status = run_sync(wf)
    assert status["state"] == "conflicts", status
    assert status["conflicts"] == ["shared.txt"]
    assert "conflict markers" in status["detail"]
    assert _git(world.tree, "rev-parse", "--verify", "MERGE_HEAD")


def test_markers_are_found_even_when_git_list_of_conflicts_is_gone(world):
    world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    message = Path(_git(world.tree, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_MSG"))
    message.write_text("Merge upstream\n", encoding="utf-8")
    _git(world.tree, "add", "shared.txt")
    status = run_sync(wf)
    assert status["state"] == "conflicts", status
    assert status["conflicts"] == ["shared.txt"]


def test_clean_merge_that_failed_to_publish_still_reaches_carry_later(world):
    upstream = world.land_upstream({"theirs.py": "value = 2\n"})
    failing = {"name": "flaky", "argv": [sys.executable, "-c", "raise SystemExit(1)"]}
    assert run_sync(world.workflow(verify={"commands": [failing]}))["state"] == "failed"
    status = run_sync(world.workflow())
    assert status["state"] == "published", status
    assert world.origin_has("force/carry", upstream)
    assert _git(world.origin, "branch", "--list", "sync/upstream") == ""


@pytest.mark.parametrize("review_branch", ["left behind", "deleted"])
def test_after_a_squash_merged_review_the_next_clean_merge_reaches_carry(world, review_branch):
    world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    world.resolve()
    assert run_sync(wf)["state"] == "awaiting_review"
    reviewed = _git(world.origin, "rev-parse", "refs/heads/sync/upstream^{tree}")
    squash = _git(world.origin, "commit-tree", reviewed, "-p", world.origin_sha("force/carry"), "-m", "squash")
    _git(world.origin, "update-ref", "refs/heads/force/carry", squash)
    if review_branch == "deleted":  # a repository may or may not delete a branch when its review merges
        _git(world.origin, "update-ref", "-d", "refs/heads/sync/upstream")
    later = world.land_upstream({"theirs.py": "value = 3\n"})
    status = run_sync(wf)
    assert status["state"] == "published", status
    assert world.origin_has("force/carry", later)


@pytest.mark.parametrize("lost", ["nothing", "the status file", "the review branch", "both"])
def test_resolution_keeping_carry_unchanged_waits_for_review_while_carry_moves(world, lost):
    world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    _git(world.tree, "checkout", "--ours", "--", "shared.txt")
    _git(world.tree, "add", "shared.txt")
    assert run_sync(wf)["state"] == "awaiting_review"
    moved = world.land_carry({"carried.txt": "ours, again\n"})
    # Nothing the sync remembers and nothing on the remote decides this: only the history does.
    if lost in ("the status file", "both"):
        (world.state / "status.json").unlink()
    if lost in ("the review branch", "both"):  # a review closed without merging
        _git(world.origin, "update-ref", "-d", "refs/heads/sync/upstream")
    status = run_sync(wf)
    assert status["state"] == "awaiting_review", status
    assert world.origin_sha("force/carry") == moved


def test_resolution_keeping_carry_unchanged_lands_once_its_history_is_merged(world):
    upstream = world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    _git(world.tree, "checkout", "--ours", "--", "shared.txt")
    _git(world.tree, "add", "shared.txt")
    status = run_sync(wf)
    assert status["state"] == "awaiting_review", status
    assert "merging it into origin/force/carry approves it" in status["detail"]
    # A reviewer accepts dropping upstream's change the only way that records it: a merge commit.
    _git(world.origin, "update-ref", "refs/heads/force/carry", world.origin_sha("sync/upstream"))
    status = run_sync(wf)
    assert status["state"] == "current", status
    assert world.origin_has("force/carry", upstream)


def test_resolution_that_keeps_carry_unchanged_still_waits_for_review(world):
    before = world.origin_sha("force/carry")
    world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    _git(world.tree, "checkout", "--ours", "--", "shared.txt")  # drop upstream's change: a reviewer's call
    _git(world.tree, "add", "shared.txt")
    assert run_sync(wf)["state"] == "awaiting_review"
    status = run_sync(wf)
    assert status["state"] == "awaiting_review", status
    assert world.origin_sha("force/carry") == before


def test_unpublished_clean_merge_someone_added_to_goes_to_review(world):
    before = world.origin_sha("force/carry")
    world.land_upstream({"theirs.py": "value = 2\n"})
    failing = {"name": "flaky", "argv": [sys.executable, "-c", "raise SystemExit(1)"]}
    assert run_sync(world.workflow(verify={"commands": [failing]}))["state"] == "failed"
    _commit(world.tree, {"carried.txt": "a hand fix\n"}, "hand fix")
    status = run_sync(world.workflow())
    assert status["state"] == "awaiting_review", status
    assert world.origin_sha("force/carry") == before


def test_publishing_to_carry_requires_verify(world):
    before = world.origin_sha("force/carry")
    world.land_upstream({"theirs.py": "value = 2\n"})
    status = run_sync(world.workflow(steps=["fetch", "measure", "prepare", "merge", "publish"]))
    assert status["state"] == "failed", status
    assert "publishing to carry needs verify before it" in status["detail"]
    assert world.origin_sha("force/carry") == before


def test_merge_someone_committed_themselves_is_still_only_reviewed(world):
    before = world.origin_sha("force/carry")
    upstream = world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    world.resolve()
    _git(world.tree, "commit", "--no-edit")
    status = run_sync(wf)
    assert status["state"] == "awaiting_review", status
    assert world.origin_has("sync/upstream", upstream)
    assert world.origin_sha("force/carry") == before


def test_branch_under_review_keeps_up_with_carry_and_upstream(world):
    world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    world.resolve()
    assert run_sync(wf)["state"] == "awaiting_review"
    ours = world.land_carry({"carried.txt": "ours, again\n"})
    theirs = world.land_upstream({"theirs.py": "value = 4\n"})
    status = run_sync(wf)
    assert status["state"] == "awaiting_review", status
    assert world.origin_has("sync/upstream", ours)
    assert world.origin_has("sync/upstream", theirs)
    assert world.origin_sha("force/carry") == ours


def test_recorded_resolution_is_replayed_and_still_reviewed(world):
    world.conflicting_upstream_change()
    wf = world.workflow()
    assert run_sync(wf)["state"] == "conflicts"
    world.resolve()
    assert run_sync(wf)["state"] == "awaiting_review"
    # The sync worktree is lost, so the same merge has to be made again.
    _git(world.dev, "worktree", "remove", "--force", str(world.tree))
    _git(world.dev, "branch", "-D", "sync/upstream")
    _git(world.origin, "update-ref", "-d", "refs/heads/sync/upstream")
    status = run_sync(wf)
    assert status["state"] == "awaiting_review", status
    assert status["rerere_resolved"] == ["shared.txt"]
    assert "line two (both)" in (world.tree / "shared.txt").read_text(encoding="utf-8")


def test_merge_that_breaks_a_carried_python_file_is_not_pushed(world):
    before = world.origin_sha("force/carry")
    world.land_upstream({"ours.py": OURS_PY_UPSTREAM_REWRITE})
    wf = world.workflow()
    status = run_sync(wf)
    assert status["state"] == "failed", status
    assert "ours.py" in status["detail"] and "do not compile" in status["detail"]
    assert world.origin_sha("force/carry") == before
    assert status["failing_since"]
    assert run_sync(wf)["failing_since"] == status["failing_since"]


def test_failing_check_stops_the_push_and_keeps_its_output(world):
    before = world.origin_sha("force/carry")
    world.land_upstream({"theirs.py": "value = 2\n"})
    check = {"name": "contract tests", "argv": [sys.executable, "-c", "print('boom'); raise SystemExit(3)"]}
    status = run_sync(world.workflow(verify={"commands": [check]}))
    assert status["state"] == "failed", status
    assert "'contract tests' exited 3" in status["detail"]
    log = next((world.state / "runs").glob("*-contract-tests.log"))
    assert "boom" in log.read_text(encoding="utf-8")
    assert world.origin_sha("force/carry") == before


def test_check_that_hangs_is_stopped(world):
    pid_file = world.root / "pid.txt"
    code = f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(600)"
    check = {"name": "hang", "argv": [sys.executable, "-c", code], "timeout_seconds": 8}
    world.land_upstream({"theirs.py": "value = 2\n"})
    status = run_sync(world.workflow(verify={"commands": [check]}))
    assert status["state"] == "failed", status
    assert "ran past 8s" in status["detail"]
    pid = int(pid_file.read_text(encoding="utf-8"))
    wait_until(lambda: not psutil.pid_exists(pid), timeout=30, what="the hung check to be gone")


def test_run_while_another_holds_the_lock_reports_running_and_writes_nothing(world):
    world.land_upstream({"theirs.py": "value = 2\n"})
    wf = world.workflow()
    with _file_lock(world.state / LOCK_FILE, threading.local(), 1.0, "held by the test"):
        assert run_sync(wf) == {"state": "running"}
    assert read_status(world.state) is None
    assert not world.tree.exists()


def test_low_disk_touches_nothing(world):
    world.land_upstream({"theirs.py": "value = 2\n"})
    status = run_sync(world.workflow(min_free_gb=10**9))
    assert status["state"] == "held", status
    assert "GB free" in status["detail"]
    assert not world.tree.exists()


@pytest.mark.parametrize("key", ["repo", "worktree"])
def test_workflow_that_points_into_the_running_install_is_refused(world, key):
    inside = install_root() if key == "repo" else install_root() / "sync-tree"
    status = run_sync(world.workflow(**{key: inside.as_posix()}))
    assert status["state"] == "failed", status
    assert "is the running install" in status["detail"]
    assert status["steps"] == []
    assert not (install_root() / "sync-tree").exists()


def test_worktree_with_someones_uncommitted_work_is_left_alone(world):
    world.land_upstream({"theirs.py": "value = 2\n"})
    wf = world.workflow()
    assert run_sync(wf)["state"] == "published"
    (world.tree / "notes.txt").write_text("mid-fix", encoding="utf-8")
    later = world.land_upstream({"theirs.py": "value = 3\n"})
    status = run_sync(wf)
    assert status["state"] == "held", status
    assert (world.tree / "notes.txt").read_text(encoding="utf-8") == "mid-fix"
    assert not world.origin_has("force/carry", later)


def test_workflow_that_only_measures_says_how_far_behind(world):
    world.land_upstream({"theirs.py": "value = 2\n"}, days_ago=2)
    status = run_sync(world.workflow(steps=["fetch", "measure"]))
    assert status["state"] == "behind", status
    assert status["behind"] == 1 and status["ahead"] == 1
    assert "1 commits (2.0 days) behind nous/main" in status["alarm"]
    assert not world.tree.exists()


def test_step_listed_without_the_step_it_needs_fails_by_name(world):
    world.land_upstream({"theirs.py": "value = 2\n"})
    status = run_sync(world.workflow(steps=["fetch", "measure", "merge"]))
    assert status["state"] == "failed", status
    assert "merge needs prepare before it" in status["detail"]


@pytest.mark.parametrize(("change", "said"), [
    ({"publsh": {}}, "publsh"),
    ({"publish": {"resolved": "push_carry"}}, "publish.resolved"),
    ({"steps": ["merge", "fetch"]}, "order"),
    ({"steps": ["fetch", "polish"]}, "polish"),
    ({"upstream": "main"}, "<remote>/<branch>"),
    ({"repo": "relative/checkout"}, "absolute"),
    ({"version": 2}, "version"),
])
def test_workflow_file_mistakes_are_refused_by_name(world, change, said):
    with pytest.raises(WorkflowError, match=re.escape(said)):
        world.workflow(**change)


def test_unusable_workflow_file_is_a_failed_status_with_an_alarm(world):
    path = world.state / "workflow.yaml"
    path.write_text("version: 1\nrepo: [not, a, path\n", encoding="utf-8")
    assert cli.main(["run", "--background", "--workflow", str(path)]) == 1
    status = read_status(world.state)
    assert status is not None
    assert status["state"] == "failed"
    assert "cannot use its workflow file" in status["alarm"]
    assert kick.read_next_check(world.state) > time.time() + 3600  # not retried on every start


def test_init_writes_a_workflow_that_loads_and_never_overwrites(world):
    path = world.root / "fresh" / "workflow.yaml"
    args = ["init", "--repo", str(world.dev), "--upstream", "nous/main", "--carry", "origin/force/carry",
            "--workflow", str(path)]
    assert cli.main(args) == 0
    wf = load_workflow(path)
    assert os.path.samefile(wf.repo, world.dev)
    assert (wf.upstream.name, wf.carry.name) == ("nous/main", "origin/force/carry")
    assert (wf.publish_clean, wf.publish_resolved) == ("push_carry", "push_branch")
    assert wf.steps == STEP_NAMES and wf.card is None
    written = path.read_text(encoding="utf-8")
    assert cli.main(args) == 1
    assert path.read_text(encoding="utf-8") == written


def test_hermes_carry_sync_reaches_the_same_commands(tmp_path, capsys):
    parser = argparse.ArgumentParser()
    build_carry_parser(parser.add_subparsers(dest="command"), cmd_carry_merge=lambda args: 0)
    args = parser.parse_args(["carry", "sync", "status", "--json", "--workflow", str(tmp_path / "none.yaml")])
    assert args.func(args) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "disabled"


def test_conflict_opens_one_card_that_names_the_files(world, monkeypatch):
    monkeypatch.setenv("HERMES_RUNTIME_DIR", str(world.root / "empty-store"))
    kb.init_db()
    world.conflicting_upstream_change()
    card = {"assignee": "merger", "model": "some-model", "provider": "some-provider"}
    wf = world.workflow(on_conflict={"card": card})
    status = run_sync(wf)
    assert status["state"] == "conflicts", status
    assert status["card"]["ok"], status["card"]
    assert "a kanban card names them" in status["detail"]
    tasks = [task for task in json.loads(kc.run_slash("list --json")) if task["title"].startswith("Resolve 1 conflicts")]
    assert len(tasks) == 1, tasks
    assert tasks[0]["assignee"] == "merger"
    shown = kc.run_slash(f"show {tasks[0]['id']}")
    assert "shared.txt" in shown and "Do not push to force/carry" in shown
    again = run_sync(wf)
    assert again["state"] == "conflicts" and again["card"] == status["card"]
    assert len([task for task in json.loads(kc.run_slash("list --json")) if task["title"].startswith("Resolve")]) == 1
