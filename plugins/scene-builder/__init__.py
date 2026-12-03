"""Scene builder v2 backend: recipe store, quote, send, swatch-batch, and the live tool path.

Quote and send take ``engine`` + ``parts``. The live tool fills engine from the
recipe store (pinned H3 mix), never from a profile's generator config.
There is no kind→model table (no Seedream, no Wan).
His H3 mix is pinned read-only. Every folder (recipe store, .md mirror, results, swatches)
is a `scene_builder.*` setting in the profile's config.yaml; nothing is defaulted in code.
Slice 3 quotes the batch Spark total first; a run without that quote is refused.
"""

from . import tools as _tools
from ._desktop_bundle import materialize_desktop_half


def register(ctx):
    """Hermes plugin entry: one quote/send tool, already on. Enable on a profile is slice 6."""
    materialize_desktop_half()
    ctx.register_tool(
        name=_tools.TOOL_NAME,
        toolset=_tools.TOOLSET,
        schema=_tools.SCHEMA,
        handler=_tools.handle,
        check_fn=_tools.already_on,
        emoji="🎬",
    )
