"""work_watch plugin — Path A read-only mail + Teams watcher."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)


# Files an older build copied into the home beside the desktop half. They are not
# part of the desktop half, and a manifest there shadows the bundled package.
_SHADOW_FILES = ("plugin.yaml", "README.md")


def _drop_shadow_files(dest_root: Path) -> None:
    """Remove the manifest an older build left in the home copy.

    Discovery reads ``$HERMES_HOME/plugins`` as the USER plugin source and user
    beats bundled (project > user > bundled), so a ``plugin.yaml`` there made the
    home folder win as a same-named user plugin with no ``__init__.py`` behind it
    -- work_watch then loaded zero tools on every start after the first. Only that
    footprint goes; a real user-installed copy (it has code) keeps its manifest.
    """
    if (dest_root / "__init__.py").is_file():
        return
    for name in _SHADOW_FILES:
        try:
            (dest_root / name).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("work_watch stale %s not removed: %s", name, type(exc).__name__)


def install_production_judge() -> None:
    """Public alias used by tests + register — wires AC-P7 local-model middle."""
    from plugins.work_watch import judge

    judge.install_production_local_model()


def materialize_desktop_half(*, hermes_home: str | None = None) -> str | None:
    """Copy this package's desktop/ half into ``$HERMES_HOME/plugins/work_watch/``.

    Desktop only loads unified halves from HERMES_HOME (and profile) plugins
    (Probe defect 3 / AC-P6). The repo ``plugins/work_watch/desktop`` path alone
    is not scanned by ``reconcileUnifiedDesktopHalves``.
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

    src_root = Path(__file__).resolve().parent
    src_desktop = src_root / "desktop"
    entry = src_desktop / "plugin.js"
    if not entry.is_file():
        return None

    dest_root = Path(home) / "plugins" / "work_watch"
    dest_desktop = dest_root / "desktop"
    try:
        dest_desktop.mkdir(parents=True, exist_ok=True)
        # Copy whole desktop tree so assets beside plugin.js travel too.
        for path in src_desktop.rglob("*"):
            if path.is_dir():
                continue
            rel = path.relative_to(src_desktop)
            target = dest_desktop / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        # Desktop only loads unified halves from HERMES_HOME (and profile) plugins
        # (Probe defect 3 / AC-P6), so the desktop half is mirrored there -- but the
        # manifest is never copied. Discovery reads the home as the USER source and
        # user beats bundled, so a ``plugin.yaml`` there made the home folder win as
        # a same-named user plugin with no ``__init__.py``, and work_watch loaded
        # zero tools on every start after the first.
        _drop_shadow_files(dest_root)
        return str(dest_desktop / "plugin.js")
    except Exception as exc:
        logger.warning("work_watch desktop materialize failed: %s", type(exc).__name__)
        return None


def register(ctx) -> None:
    """Register tools + slash command + poll scheduler. Dashboard API via dashboard/manifest."""
    from plugins.work_watch import judge, service
    from plugins.work_watch.constants import PLUGIN_LABEL, REFRESH_TOKEN_ENV

    # Desktop half → HERMES_HOME so Settings / Work watch appear after reload.
    try:
        materialize_desktop_half()
    except Exception as exc:
        logger.debug("desktop materialize skipped: %s", type(exc).__name__)

    # AC-P7: production local-model middle (never leave bare → Tier-3 no_action_signal).
    try:
        judge.install_production_local_model()
    except Exception as exc:
        logger.warning("work_watch local-model middle not installed: %s", type(exc).__name__)

    # Background poll + digest (AC-P4 / AC-P5) — spawn_context_thread inside.
    try:
        service.start_poll_scheduler()
    except Exception as exc:
        logger.warning("work_watch poll scheduler not started: %s", type(exc).__name__)

    def _status_tool(args=None, **kwargs):
        snap = service.settings_snapshot()
        # Never include tokens
        return json.dumps(snap, indent=2)

    def _poll_tool(args=None, **kwargs):
        return json.dumps(service.run_once(), indent=2)

    def _revoke_tool(args=None, **kwargs):
        from plugins.work_watch import auth

        service.stop_poll_scheduler()
        out = auth.revoke()
        # Restart scheduler so Off state still ticks (zero Graph when unsigned).
        try:
            service.start_poll_scheduler()
        except Exception:
            pass
        return json.dumps(out, indent=2)

    def _flags_tool(args=None, **kwargs):
        from plugins.work_watch import store

        with store.open_store() as conn:
            payload = {
                "summary": store.board_summary(conn),
                "flags": store.list_flags(conn, include_local_content=False),
            }
        return json.dumps(payload, indent=2)

    status_schema = {
        "name": "work_watch_status",
        "description": (
            f"Show {PLUGIN_LABEL} status (Off/Signed in/etc). "
            f"Never returns tokens. Setting name: {REFRESH_TOKEN_ENV}."
        ),
        "parameters": {"type": "object", "properties": {}, "required": []},
    }
    poll_schema = {
        "name": "work_watch_poll",
        "description": "Run one Work watch poll pass (local judge). No-op Graph when unsigned.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    }
    revoke_schema = {
        "name": "work_watch_revoke",
        "description": "Revoke local Graph refresh token and stop the reader.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    }
    flags_schema = {
        "name": "work_watch_flags",
        "description": "List Work watch flags as counts + why tags (no message bodies).",
        "parameters": {"type": "object", "properties": {}, "required": []},
    }

    for name, schema, handler, emoji in (
        ("work_watch_status", status_schema, _status_tool, "📬"),
        ("work_watch_poll", poll_schema, _poll_tool, "🔄"),
        ("work_watch_revoke", revoke_schema, _revoke_tool, "🔓"),
        ("work_watch_flags", flags_schema, _flags_tool, "🏁"),
    ):
        ctx.register_tool(
            name=name,
            toolset="work_watch",
            schema=schema,
            handler=handler,
            emoji=emoji,
        )

    def _cmd(raw_args: str = "") -> str:
        arg = (raw_args or "").strip().lower()
        if arg in {"", "status"}:
            return _status_tool()
        if arg in {"poll", "run"}:
            return _poll_tool()
        if arg == "revoke":
            return _revoke_tool()
        if arg == "flags":
            return _flags_tool()
        if arg in {"sign-in", "signin", "login"}:
            from plugins.work_watch import auth

            return json.dumps(auth.start_device_code_sign_in(), indent=2)
        return "Usage: /work-watch [status|poll|flags|revoke|sign-in]"

    ctx.register_command(
        name="work-watch",
        handler=_cmd,
        description="Work mail + Teams watcher status / poll / revoke / sign-in",
        args_hint="[status|poll|flags|revoke|sign-in]",
    )

    def _cli_setup(parser):
        sub = parser.add_subparsers(dest="work_watch_cmd")
        sub.add_parser("status", help="Show status")
        sub.add_parser("poll", help="One poll pass")
        sub.add_parser("flags", help="List flags (no bodies)")
        sub.add_parser("revoke", help="Revoke refresh token")
        sub.add_parser("sign-in", help="Start device-code sign-in")

    def _cli_handler(args):
        cmd = getattr(args, "work_watch_cmd", None) or "status"
        print(_cmd(cmd.replace("_", "-")))
        return 0

    ctx.register_cli_command(
        name="work-watch",
        help="Work mail + Teams watcher",
        setup_fn=_cli_setup,
        handler_fn=_cli_handler,
        description="Path A delegated Graph watcher (local judge, Work watch page).",
    )
