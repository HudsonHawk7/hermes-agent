"""The workflow file: which repo, which two branches, which steps, and what may be pushed.

The file is parsed once, where it enters, into frozen records. A key this version does not know
is an error, never ignored: a typo in ``publish`` must not silently become the default.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml.error import YAMLError

from hermes_yaml import safe_load

VERSION = 1
STEP_NAMES = ("fetch", "measure", "prepare", "merge", "verify", "publish")
PUBLISH_CLEAN = ("push_carry", "push_branch", "none")
# A merge someone had to resolve is reviewed before it reaches carry, so push_carry is not offered.
PUBLISH_RESOLVED = ("push_branch", "none")

_TOP_KEYS = frozenset({
    "version", "repo", "upstream", "carry", "worktree", "sync_branch", "check_every_hours",
    "start_delay_seconds", "min_free_gb", "alarm_after_days", "steps", "verify", "publish",
    "on_conflict",
})


class WorkflowError(Exception):
    """The workflow file is missing, unreadable, or asks for something this version does not do."""


@dataclass(frozen=True)
class Ref:
    remote: str
    branch: str

    @property
    def name(self) -> str:
        return f"{self.remote}/{self.branch}"

    @property
    def tracking(self) -> str:
        return f"refs/remotes/{self.remote}/{self.branch}"


@dataclass(frozen=True)
class VerifyCommand:
    name: str
    argv: tuple[str, ...]
    env: Mapping[str, str]
    timeout_seconds: float


@dataclass(frozen=True)
class ConflictCard:
    assignee: str
    model: str
    provider: str


@dataclass(frozen=True)
class Workflow:
    path: Path
    repo: Path
    upstream: Ref
    carry: Ref
    worktree: Path
    sync_branch: str
    check_every_hours: float
    start_delay_seconds: float
    min_free_gb: float
    alarm_after_days: float
    steps: tuple[str, ...]
    compile_python: bool
    verify_commands: tuple[VerifyCommand, ...]
    publish_clean: str
    publish_resolved: str
    card: ConflictCard | None

    @property
    def state_dir(self) -> Path:
        """Status, the run lock and the run records live beside the workflow file."""
        return self.path.parent


def _mapping(value: Any, where: str) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise WorkflowError(f"{where} must be a mapping")
    return value


def _only(raw: Mapping[str, Any], allowed: frozenset[str], where: str) -> None:
    unknown = sorted(str(key) for key in raw if key not in allowed)
    if unknown:
        raise WorkflowError(f"{where} has keys this version does not know: {', '.join(unknown)}")


def _text(raw: Mapping[str, Any], key: str, where: str, default: str | None = None) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise WorkflowError(f"{where}{key} must be a non-empty string")
    return value.strip()


def _number(raw: Mapping[str, Any], key: str, default: float, where: str = "") -> float:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise WorkflowError(f"{where}{key} must be a number that is not negative")
    return float(value)


def _choice(raw: Mapping[str, Any], key: str, allowed: tuple[str, ...], default: str, where: str) -> str:
    value = raw.get(key, default)
    if value not in allowed:
        raise WorkflowError(f"{where}{key} must be one of: {', '.join(allowed)}")
    return value


def _ref(raw: Mapping[str, Any], key: str) -> Ref:
    remote, slash, branch = _text(raw, key, "").partition("/")
    if not slash or not remote or not branch:
        raise WorkflowError(f"{key} must be <remote>/<branch>")
    return Ref(remote, branch)


def _absolute(raw: Mapping[str, Any], key: str, default: str | None = None) -> Path:
    path = Path(_text(raw, key, "", default)).expanduser()
    if not path.is_absolute():
        raise WorkflowError(f"{key} must be an absolute path")
    return path


def _steps(raw: Mapping[str, Any]) -> tuple[str, ...]:
    value = raw.get("steps", list(STEP_NAMES))
    if not isinstance(value, list) or not value:
        raise WorkflowError("steps must be a non-empty list")
    unknown = [str(name) for name in value if name not in STEP_NAMES]
    if unknown:
        raise WorkflowError(f"steps names unknown steps: {', '.join(unknown)}. Known: {', '.join(STEP_NAMES)}")
    if [name for name in STEP_NAMES if name in value] != value:
        raise WorkflowError(f"steps must keep this order, each at most once: {', '.join(STEP_NAMES)}")
    return tuple(value)


def _verify_command(raw: Any, index: int) -> VerifyCommand:
    where = f"verify.commands[{index}]."
    entry = _mapping(raw, where.rstrip("."))
    _only(entry, frozenset({"name", "argv", "env", "timeout_seconds"}), where.rstrip("."))
    argv = entry.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(part, str) and part for part in argv):
        raise WorkflowError(f"{where}argv must be a non-empty list of strings")
    env = _mapping(entry.get("env"), f"{where}env")
    if not all(isinstance(key, str) and isinstance(value, str) for key, value in env.items()):
        raise WorkflowError(f"{where}env must map strings to strings")
    timeout = _number(entry, "timeout_seconds", 1800.0, where)
    if timeout <= 0:
        raise WorkflowError(f"{where}timeout_seconds must be above zero")
    return VerifyCommand(_text(entry, "name", where), tuple(argv), dict(env), timeout)


def _verify(raw: Mapping[str, Any]) -> tuple[bool, tuple[VerifyCommand, ...]]:
    verify = _mapping(raw.get("verify"), "verify")
    _only(verify, frozenset({"compile_python", "commands"}), "verify")
    compile_python = verify.get("compile_python", True)
    if not isinstance(compile_python, bool):
        raise WorkflowError("verify.compile_python must be true or false")
    commands = verify.get("commands") or []
    if not isinstance(commands, list):
        raise WorkflowError("verify.commands must be a list")
    return compile_python, tuple(_verify_command(entry, index) for index, entry in enumerate(commands))


def _card(raw: Mapping[str, Any]) -> ConflictCard | None:
    on_conflict = _mapping(raw.get("on_conflict"), "on_conflict")
    _only(on_conflict, frozenset({"card"}), "on_conflict")
    if on_conflict.get("card") is None:
        return None
    card = _mapping(on_conflict["card"], "on_conflict.card")
    _only(card, frozenset({"assignee", "model", "provider"}), "on_conflict.card")
    where = "on_conflict.card."
    return ConflictCard(_text(card, "assignee", where), _text(card, "model", where), _text(card, "provider", where))


def parse_workflow(raw: Any, path: Path) -> Workflow:
    top = _mapping(raw, "the workflow file")
    _only(top, _TOP_KEYS, "the workflow file")
    if top.get("version") != VERSION:
        raise WorkflowError(f"version must be {VERSION}")
    repo = _absolute(top, "repo")
    publish = _mapping(top.get("publish"), "publish")
    _only(publish, frozenset({"clean", "resolved"}), "publish")
    compile_python, commands = _verify(top)
    return Workflow(
        path=path,
        repo=repo,
        upstream=_ref(top, "upstream"),
        carry=_ref(top, "carry"),
        worktree=_absolute(top, "worktree", str(repo.parent / f"{repo.name}-upstream-sync")),
        sync_branch=_text(top, "sync_branch", "", "sync/upstream"),
        check_every_hours=_number(top, "check_every_hours", 6.0),
        start_delay_seconds=_number(top, "start_delay_seconds", 180.0),
        min_free_gb=_number(top, "min_free_gb", 10.0),
        alarm_after_days=_number(top, "alarm_after_days", 1.0),
        steps=_steps(top),
        compile_python=compile_python,
        verify_commands=commands,
        # With no publish section nothing reaches carry by itself; the template opts in.
        publish_clean=_choice(publish, "clean", PUBLISH_CLEAN, "push_branch", "publish."),
        publish_resolved=_choice(publish, "resolved", PUBLISH_RESOLVED, "push_branch", "publish."),
        card=_card(top),
    )


def load_workflow(path: Path) -> Workflow:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise WorkflowError(f"Could not read the workflow file {path}: {exc}") from exc
    try:
        raw = safe_load(text)
    except YAMLError as exc:
        raise WorkflowError(f"{path} is not valid YAML: {exc}") from exc
    try:
        return parse_workflow(raw, path)
    except WorkflowError as exc:
        raise WorkflowError(f"{path}: {exc}") from exc


_TEMPLATE = """\
# Upstream sync workflow. Hermes reads this file when it starts; deleting it turns the sync off.
# The steps run in order, each one a named function in hermes_cli/carry_sync/steps.py.
# No model runs anywhere in it.
version: 1

# The checkout the sync works in. Never the live install: the merge happens in a worktree of
# this repo, and the live install is only ever changed by the normal update path.
repo: {repo}
upstream: {upstream}   # <remote>/<branch> to catch up to
carry: {carry}   # <remote>/<branch> that carries our changes
worktree: {worktree}   # the sync's own worktree, created on first use
sync_branch: {sync_branch}   # that worktree's local branch, and the name of the review branch

check_every_hours: 6       # a start of Hermes runs the sync at most this often
start_delay_seconds: 180   # the background child waits this long, so it never competes with a start
min_free_gb: 10            # with less free disk than this the sync holds and says so
alarm_after_days: 1        # status carries an alarm once carry is this far behind

steps: [fetch, measure, prepare, merge, verify, publish]

verify:
  compile_python: true     # every Python file we carry must still compile after the merge
  commands: []             # extra checks, run in the worktree; a non-zero exit fails the run
  # - name: carry tests
  #   argv: [bash, scripts/run_tests.sh, tests/hermes_cli/test_carry_merge.py, -j, "2"]
  #   env: {{HERMES_PYTHON: /path/to/the/test/python}}
  #   timeout_seconds: 1800

publish:
  clean: push_carry        # a merge with no conflicts that passed verify: push_carry | push_branch | none
  resolved: push_branch    # a merge someone had to resolve is reviewed first: push_branch | none

# on_conflict:
#   card:                  # open one kanban card that names the conflicted files
#     assignee: <profile>
#     model: <model>
#     provider: <provider>
"""


def render_template(*, repo: Path, upstream: str, carry: str, worktree: Path, sync_branch: str) -> str:
    """The text ``hermes carry sync init`` writes. Values are JSON strings, which YAML reads as-is."""
    return _TEMPLATE.format(
        repo=json.dumps(repo.as_posix()),
        upstream=json.dumps(upstream),
        carry=json.dumps(carry),
        worktree=json.dumps(worktree.as_posix()),
        sync_branch=json.dumps(sync_branch),
    )
