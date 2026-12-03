"""Keep the carry branch up to date with upstream, with no agent and no scheduled job.

A start of Hermes asks one cheap question (is a check due?) and, when it is, starts a detached
low-priority child. The child runs the steps a workflow file names, in order: fetch, measure,
prepare, merge, verify, publish. A merge that needs no judgment is pushed by the child itself; a
merge that stops on conflicts is left in its own worktree with the exact file list, which is the
only part an agent is asked to do.

Siblings: ``kick`` (the start-path question and the detached spawn), ``workflow`` (the workflow
file and its template), ``gitrun`` (bounded git calls), ``steps`` (one function per step and the
name -> step table), ``runner`` (the run lock, the step loop, status and run records), ``cli``
(``hermes carry sync run|status|init``).

The surface is exported lazily (PEP 562): every ``hermes`` start imports ``kick`` through this
package, and an eager import of the runner would add the YAML parser and the lock helpers to
that start.
"""

import importlib

# name -> module owning it: the single source of truth for __all__ and __getattr__.
_LAZY_EXPORTS: dict[str, str] = {
    "kick_on_start": "hermes_cli.carry_sync.kick",
    "load_workflow": "hermes_cli.carry_sync.workflow",
    "read_status": "hermes_cli.carry_sync.runner",
    "run_sync": "hermes_cli.carry_sync.runner",
}

__all__ = sorted(_LAZY_EXPORTS)


def __getattr__(name: str):
    """Resolve and cache a public name on first access (PEP 562)."""
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_name), name)
    globals()[name] = value
    return value
