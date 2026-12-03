"""Temple Guard plugin — watch-only v1.

Sensors read, one pinned local model explains, a deterministic second check
says whether it agrees, and every look lands in a hash-chained audit log.
No action runs: taps are recorded intent that say "v2".
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def _copy_when_free(src: Path, target: Path, tries: int = 6) -> None:
    """Copy ``src`` over ``target`` without ever exposing a half-written file.

    On Windows a reader (another gateway, the desktop, an editor's indexer) can
    hold the destination open, and ``shutil.copy2`` then raises PermissionError
    after truncating. Write beside it, skip when the bytes already match, and
    retry the replace a few times before giving up.
    """
    import time

    data = src.read_bytes()
    if target.is_file():
        try:
            if target.read_bytes() == data:
                return
        except OSError:
            pass
    tmp = target.with_name(target.name + ".tg-tmp")
    tmp.write_bytes(data)
    for attempt in range(tries):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if attempt == tries - 1:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * (attempt + 1))


# Files an older build copied into the home beside the desktop half. They are not
# part of the desktop half, and a manifest there shadows the bundled package.
_SHADOW_FILES = ("plugin.yaml", "README.md")


def _drop_shadow_files(dest_root: Path) -> None:
    """Remove the manifest an older build left in the home copy.

    A folder with no ``__init__.py`` cannot provide a single tool, so a manifest
    beside it only shadows the bundled package -- that is the bug's footprint and
    it goes. A real user-installed copy (it has code) keeps its manifest.
    """
    if (dest_root / "__init__.py").is_file():
        return
    for name in _SHADOW_FILES:
        try:
            (dest_root / name).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("temple_guard stale %s not removed: %s", name, type(exc).__name__)


def materialize_desktop_half(*, hermes_home: str | None = None) -> str | None:
    """Copy this package's ``desktop/`` half into ``$HERMES_HOME/plugins/temple_guard/``.

    Desktop only loads unified halves from HERMES_HOME (and profile) plugins, so
    the repo path alone would never render the panel.

    Copy the desktop half ONLY, never the manifest. Discovery reads
    ``$HERMES_HOME/plugins`` as the USER plugin source and user outranks bundled
    (project > user > bundled), so a ``plugin.yaml`` in that home folder made the
    home copy win as a same-named user plugin -- and the folder has no
    ``__init__.py``, so temple_guard loaded zero tools on every start after the
    first. A manifest-free home folder is a desktop-only copy the loader ignores.
    """
    import os

    home = hermes_home or os.environ.get("HERMES_HOME") or ""
    if not home:
        try:
            from hermes_cli.config import get_hermes_home

            home = str(get_hermes_home())
        except Exception:
            return None
    if not home:
        return None

    src_desktop = Path(__file__).resolve().parent / "desktop"
    entry = src_desktop / "plugin.js"
    if not entry.is_file():
        return None

    dest_root = Path(home) / "plugins" / "temple_guard"
    dest_desktop = dest_root / "desktop"
    try:
        dest_desktop.mkdir(parents=True, exist_ok=True)
        for path in src_desktop.rglob("*"):
            if path.is_dir():
                continue
            target = dest_desktop / path.relative_to(src_desktop)
            target.parent.mkdir(parents=True, exist_ok=True)
            _copy_when_free(path, target)
        _drop_shadow_files(dest_root)
        return str(dest_desktop / "plugin.js")
    except Exception as exc:
        logger.warning("temple_guard desktop materialize failed: %s", type(exc).__name__)
        return None


def register(ctx) -> None:
    """Register tools, a slash command and a CLI command. API via dashboard/manifest."""
    from plugins.temple_guard import constants as C, service

    try:
        materialize_desktop_half()
    except Exception as exc:
        logger.debug("temple_guard desktop materialize skipped: %s", type(exc).__name__)

    def _status(args=None, **kwargs):
        return json.dumps(service.status(), indent=2)

    def _scan(args=None, **kwargs):
        return json.dumps(service.run_cycle(), indent=2)

    def _chain(args=None, **kwargs):
        return json.dumps(service.verify_chain(), indent=2)

    def _tap(args=None, **kwargs):
        args = args or {}
        return json.dumps(service.tap(str(args.get("id") or ""), str(args.get("action") or "")), indent=2)

    schemas = {
        "temple_guard_status": (
            "Show Temple Guard status: watching, the four named settings, model pin, "
            "second check, chain and today's taps. Never returns file contents.",
            {"type": "object", "properties": {}, "required": []},
            _status,
            "🛡️",
        ),
        "temple_guard_scan": (
            "Look once: diff sensors against the baseline, explain each new thing with the "
            "pinned local model, second-check it, and append to the audit log. Runs nothing.",
            {"type": "object", "properties": {}, "required": []},
            _scan,
            "👁️",
        ),
        "temple_guard_chain": (
            "Check the audit chain: recompute every hash and report the first disagreeing row.",
            {"type": "object", "properties": {}, "required": []},
            _chain,
            "🔗",
        ),
        "temple_guard_tap": (
            "Record a Quarantine / Block / Allow-once tap. In v1 this only logs the intent "
            'and answers "v2"; no action runs.',
            {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Alert id, e.g. proc-1a2b3c4d"},
                    "action": {"type": "string", "enum": list(C.TAP_ACTIONS)},
                },
                "required": ["id", "action"],
            },
            _tap,
            "👆",
        ),
    }
    for name, (description, parameters, handler, emoji) in schemas.items():
        ctx.register_tool(
            name=name,
            toolset="temple_guard",
            schema={"name": name, "description": description, "parameters": parameters},
            handler=handler,
            emoji=emoji,
        )

    def _cmd(raw_args: str = "") -> str:
        arg = (raw_args or "").strip().lower()
        if arg in {"", "status"}:
            return _status()
        if arg in {"scan", "look"}:
            return _scan()
        if arg in {"chain", "check"}:
            return _chain()
        return "Usage: /temple-guard [status|scan|chain]"

    ctx.register_command(
        name="temple-guard",
        handler=_cmd,
        description="Temple Guard: status, one watch pass, chain check",
        args_hint="[status|scan|chain]",
    )

    def _cli_setup(parser):
        sub = parser.add_subparsers(dest="temple_guard_cmd")
        sub.add_parser("status", help="Show status")
        sub.add_parser("scan", help="One watch pass (runs nothing)")
        sub.add_parser("chain", help="Check the audit chain")

    def _cli_handler(args):
        print(_cmd(getattr(args, "temple_guard_cmd", None) or "status"))
        return 0

    ctx.register_cli_command(
        name="temple-guard",
        help="Temple Guard watch-only guard",
        setup_fn=_cli_setup,
        handler_fn=_cli_handler,
    )

    try:
        service.start_watcher()
    except Exception as exc:
        logger.warning("temple_guard watcher not started: %s", type(exc).__name__)
