"""Hermes plugin entry. Read and paper tools only."""
import logging

from . import tools as _tools
from ._desktop_bundle import materialize_desktop_half

logger = logging.getLogger(__name__)


def register(ctx):
    materialize_desktop_half()
    for name in _tools.TOOLS:
        ctx.register_tool(
            name=name,
            toolset=_tools.TOOLSET,
            schema=_tools.SCHEMAS[name],
            handler=lambda args, _name=name, **_kw: _tools.handle(_name, args),
            check_fn=_tools.already_on,
            emoji="📈",
        )
    try:
        from .cup import runner
        runner.ensure_running(ctx)
    except Exception:
        logger.exception("Kalshi Cup runner hook failed; the desk's tools are registered without it")
