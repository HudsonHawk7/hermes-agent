"""``hermes carry sync run|status|init``: the upstream sync by hand, and what the child runs.

Only argument wiring is imported at module level: ``hermes`` builds this parser on every start.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Exit codes of ``run``: someone has work to do (2) is told apart from a step that broke (1).
_EXIT = {"failed": 1, "conflicts": 2, "held": 2}


def _workflow_path(args: argparse.Namespace) -> Path:
    from hermes_cli.carry_sync.kick import default_workflow_path

    return Path(args.workflow).expanduser().resolve() if args.workflow else default_workflow_path()


def _cmd_run(args: argparse.Namespace) -> int:
    from hermes_cli.carry_sync.runner import record_failure, run_sync
    from hermes_cli.carry_sync.workflow import WorkflowError, load_workflow

    path = _workflow_path(args)
    try:
        workflow = load_workflow(path)
    except WorkflowError as exc:
        print(str(exc), file=sys.stderr)
        if path.is_file():
            record_failure(path.parent, str(exc), alarm=f"the upstream sync cannot use its workflow file: {exc}")
        return 1
    status = run_sync(workflow, background=args.background, say=None if args.background else print)
    if not args.background:
        print(f"state: {status['state']}")
        if status.get("alarm"):
            print(f"alarm: {status['alarm']}")
    return _EXIT.get(status["state"], 0)


def _cmd_status(args: argparse.Namespace) -> int:
    from hermes_cli.carry_sync.runner import read_status

    path = _workflow_path(args)
    if not path.is_file():
        status = {"state": "disabled", "detail": f"no workflow file at {path}"}
    else:
        status = read_status(path.parent) or {"state": "never_ran", "detail": "the sync has not finished a run yet"}
    if args.json:
        print(json.dumps(status, indent=2))
        return 0
    print(f"state: {status['state']}")
    print(f"detail: {status.get('detail') or '-'}")
    if status.get("behind") is not None:
        old = " (from an earlier run)" if status.get("stale") else ""
        print(f"behind: {status['behind']} commits, {status.get('behind_days')} days{old}")
    for name in status.get("conflicts") or []:
        print(f"conflict: {name}")
    if status.get("checked_at"):
        print(f"checked: {status['checked_at']}, next: {status.get('next_check_at')}")
    if status.get("alarm"):
        print(f"alarm: {status['alarm']}")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    from hermes_cli.carry_sync.workflow import WorkflowError, parse_workflow, render_template
    from hermes_yaml import safe_load

    path = _workflow_path(args)
    if path.exists():
        print(f"{path} already exists. Edit it, or delete it to start over.", file=sys.stderr)
        return 1
    repo = Path(args.repo).expanduser().resolve()
    if not (repo / ".git").exists():
        print(f"Not a git checkout: {repo}", file=sys.stderr)
        return 1
    worktree = Path(args.worktree).expanduser().resolve() if args.worktree else (
        repo.parent / f"{repo.name}-upstream-sync")
    text = render_template(
        repo=repo, upstream=args.upstream, carry=args.carry, worktree=worktree, sync_branch=args.sync_branch)
    try:
        parse_workflow(safe_load(text), path)
    except WorkflowError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {path}. The sync runs in the background the next time Hermes starts.")
    return 0


_COMMANDS = {"run": _cmd_run, "status": _cmd_status, "init": _cmd_init}


def run_cli(args: argparse.Namespace) -> int:
    return _COMMANDS[args.sync_command](args)


def add_sync_actions(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="sync_command", required=True)
    workflow_help = "Workflow file to use. Default: carry-sync/workflow.yaml under the Hermes root."

    run = actions.add_parser("run", help="Run the workflow's steps once, now")
    run.add_argument("--background", action="store_true",
                     help="The form a start of Hermes uses: wait out the start, print nothing.")
    run.add_argument("--workflow", default=None, help=workflow_help)

    status = actions.add_parser("status", help="Show what the last run found")
    status.add_argument("--json", action="store_true", help="Print the status file as JSON")
    status.add_argument("--workflow", default=None, help=workflow_help)

    init = actions.add_parser("init", help="Write a workflow file, which turns the sync on")
    init.add_argument("--repo", required=True, help="Checkout the sync works in. Never the live install.")
    init.add_argument("--upstream", required=True, help="<remote>/<branch> to catch up to")
    init.add_argument("--carry", required=True, help="<remote>/<branch> that carries our changes")
    init.add_argument("--worktree", default=None, help="The sync's own worktree. Default: beside the repo.")
    init.add_argument("--sync-branch", default="sync/upstream",
                      help="Local branch of that worktree and name of the review branch")
    init.add_argument("--workflow", default=None, help=workflow_help)


def add_sync_parser(nested: argparse._SubParsersAction) -> None:
    """Hang ``sync`` under ``hermes carry``."""
    sync = nested.add_parser("sync", help="Merge upstream into the carry branch, with no agent")
    add_sync_actions(sync)
    sync.set_defaults(func=run_cli)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hermes carry sync", description="Merge upstream into the carry branch, with no agent.")
    add_sync_actions(parser)
    return run_cli(parser.parse_args(argv))
