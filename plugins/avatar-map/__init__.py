"""The avatar map: her library of short clips that all start and end on a named pose, the routes she plans through
them on a call, and the off-call steps that make a clip fit the library (normalize, boomerang, anchor check).
Everything hangs on one setting, ``avatar_map.library_dir``; unset means the feature is off.

Deployed like every Force media plugin: this folder copied whole into the profile with ``force_media_core``
inside it (``install.py``), imported relatively, loaded by Hermes as a package rooted here."""

from ._desktop_bundle import materialize_desktop_half


def register(ctx):
    """Hermes' plugin entry: the seven tools, withdrawn by ``check_fn`` while avatar_map.library_dir is unset. The
    profile home, config reader and event bridge are Hermes' own; the service never imports them itself."""
    materialize_desktop_half()
    import os
    from pathlib import Path

    from hermes_cli.config import load_config_readonly
    from hermes_cli.plugin_events import broadcast_plugin_event
    from hermes_constants import get_hermes_home

    from . import tools
    from . import chips as chips_mod
    from .ops import OpStore
    from .service import MovesService

    # the store is made on first real use, so an off feature leaves no file under the profile home
    from .build import child_env_with_key
    renderer = chips_mod.live_renderer(load_config_readonly, get_hermes_home(),
                                       lambda name: os.environ.get(name), child_env_with_key)
    store_path = Path(get_hermes_home()) / "avatar-map" / "ops.db"
    service = MovesService(load_config_readonly, lambda: OpStore(store_path),
                           broadcast_plugin_event, clip_renderer=renderer, store_path=store_path)
    for name, handler in tools.handlers(service).items():
        ctx.register_tool(name=name, toolset=tools.TOOLSET, schema=tools.SCHEMAS[name], handler=handler,
                          check_fn=lambda: tools.tools_available(load_config_readonly()), emoji="🎞️")

    # S5's door: hermes avatar-map build <sceneSet>. Registered even while the library is unset so the
    # GM can type the command; the handler names the missing setting instead of hiding the verb.
    from . import build as build_mod

    def setup_fn(parser):
        build_mod.add_arguments(parser)

    def handler_fn(args):
        cfg = load_config_readonly()
        return build_mod.run_cli(args, cfg, get_hermes_home(),
                                 lambda name: os.environ.get(name),
                                 build_mod.child_env_with_key)

    ctx.register_cli_command("avatar-map", "build a scene set of library clips from one still",
                             setup_fn, handler_fn)
