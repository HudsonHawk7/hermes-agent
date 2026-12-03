"""Hermes plugin entry. Read and paper tools only."""
from . import tools as _tools
from ._desktop_bundle import materialize_desktop_half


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
