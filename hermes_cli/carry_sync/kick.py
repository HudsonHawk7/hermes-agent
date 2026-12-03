"""The start-path half of the upstream sync: one cheap question, then a detached child.

Every ``hermes`` start calls :func:`kick_on_start`. With no workflow file that is a single
``stat``. With one, it reads a one-line stamp, and only when a check is due does it start the
child that does the work. Nothing here parses YAML, runs git or waits on anything.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from hermes_constants import get_default_hermes_root

logger = logging.getLogger(__name__)

STATE_FOLDER = "carry-sync"
WORKFLOW_FILE = "workflow.yaml"
NEXT_CHECK_FILE = "next-check"
# Opening Desktop starts several backends at once. The first one pushes the next check out by
# this long before it spawns, so the rest see a check that is not due; the child then writes
# the real interval. A child that dies early is retried after this hold.
SPAWN_HOLD_SECONDS = 600.0


def default_workflow_path() -> Path:
    """The workflow file of this Hermes root. Its presence is what turns the sync on."""
    return get_default_hermes_root() / STATE_FOLDER / WORKFLOW_FILE


def read_next_check(state_dir: Path) -> float:
    """Epoch seconds of the next due check; 0 (due now) when the stamp is missing or unreadable."""
    try:
        return float((state_dir / NEXT_CHECK_FILE).read_text(encoding="utf-8-sig").strip())
    except (OSError, ValueError):
        return 0.0


def write_next_check(state_dir: Path, when: float) -> None:
    target = state_dir / NEXT_CHECK_FILE
    scratch = target.with_name(f"{NEXT_CHECK_FILE}.{os.getpid()}.tmp")
    scratch.write_text(f"{when:.0f}\n", encoding="utf-8")
    os.replace(scratch, target)


def child_argv() -> list[str]:
    """The child's command: this installation's runtime running the sync in background form."""
    from hermes_cli._launchers import runtime_command
    from pm.paths import install_root

    return runtime_command(install_root(), ("run", "--background"), module="hermes_cli.carry_sync")


def kick_on_start() -> bool:
    """Start the background sync when a check is due. True when a child was started.

    Never raises and never prints: a start must not fail, slow down or change its output for
    the upstream sync.
    """
    try:
        workflow = default_workflow_path()
        if not workflow.is_file():
            return False
        now = time.time()
        if now < read_next_check(workflow.parent):
            return False
        write_next_check(workflow.parent, now + SPAWN_HOLD_SECONDS)
        from hermes_cli.default_plugins import _popen_detached

        _popen_detached(child_argv())
        return True
    except Exception:
        logger.warning("upstream sync was not started (continuing)", exc_info=True)
        return False
