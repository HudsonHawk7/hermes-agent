"""Bundled-plugin desktop materializer (HermesForce fork).

These Force media panes now ship bundled in the fork (``plugins/<name>/``). The
desktop app only renders a plugin's pane from a half under
``$HERMES_HOME/plugins/<name>/desktop/plugin.js`` (and the per-profile home); it
never reads the bundled repo path. So copy the built ``plugin.js`` there at
register time. In Force_2.1 that same copy was done by ``install.py`` at install
time -- which is exactly what left these panes untracked in the home and wiped
on every ``hermes update``.

Copy ONLY the desktop half (``desktop/plugin.js``), never ``plugin.yaml``. The
host's ``reconcile_desktop_halves`` publishes a pane to the desktop from
``$HERMES_HOME/plugins/<name>/desktop/plugin.js`` and needs no manifest there. A
``plugin.yaml`` in that home dir, though, makes the Python loader treat the home
copy as a same-named *user* plugin that outranks the bundled one
(project > user > bundled) yet has no ``__init__.py`` -- so the pane would load
zero tools and disable itself on the second process start. Dropping the manifest
keeps it a desktop-only home copy the loader ignores, so the bundled pane keeps
loading on every start.

This file is byte-identical in each pane (a drift test guards that). It derives
the plugin's name from its own directory, so one body serves all three.
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)


def _copy_when_free(src: Path, target: Path, tries: int = 6) -> None:
    """Replace ``target`` with ``src`` atomically, tolerating a Windows reader.

    The desktop or a gateway can hold ``plugin.js`` open; ``os.replace`` then
    raises ``PermissionError`` after a plain copy has already truncated it. Skip
    when the bytes already match, otherwise write beside it and retry the
    replace a few times before giving up.
    """
    data = src.read_bytes()
    if target.is_file():
        try:
            if target.read_bytes() == data:
                return
        except OSError:
            pass
    target.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp name: with multiplex_profiles, register() runs once per profile
    # in one gateway process, so several calls can land here at once; a shared temp
    # name would let them clobber each other's write before the atomic replace.
    tmp = target.with_name(f"{target.name}.{os.getpid()}-{time.time_ns()}.fm-tmp")
    try:
        tmp.write_bytes(data)
        for attempt in range(tries):
            try:
                os.replace(tmp, target)
                return
            except PermissionError:
                if attempt == tries - 1:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        # os.replace consumes tmp on success; on every failure path (writes that
        # raise, PermissionError exhausted, any other OSError) unlink the leftover.
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def materialize_desktop_half(*, hermes_home: str | None = None) -> str | None:
    """Copy this pane's built ``desktop/plugin.js`` into ``$HERMES_HOME/plugins/<name>/desktop/``.

    Returns the destination path, or ``None`` when there is nothing to do (no
    built half) or no resolvable home. Never raises: a desktop-copy failure must
    not stop the backend half from registering. Deliberately copies no
    ``plugin.yaml`` -- see the module docstring.
    """
    here = Path(__file__).resolve().parent
    entry = here / "desktop" / "plugin.js"
    if not entry.is_file():
        return None
    home = hermes_home or os.environ.get("HERMES_HOME") or ""
    if not home:
        try:
            from hermes_cli.config import get_hermes_home

            home = str(get_hermes_home())
        except Exception:
            return None
    if not home:
        return None
    name = here.name
    dest = Path(home) / "plugins" / name
    try:
        _copy_when_free(entry, dest / "desktop" / "plugin.js")
        return str(dest / "desktop" / "plugin.js")
    except Exception as exc:
        logger.warning("%s desktop half not materialized: %s", name, type(exc).__name__)
        return None
