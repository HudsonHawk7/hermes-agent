"""Hermes imports this file BY PATH in its plugin host (hermes_cli/plugin_host_child.py: spec_from_file_location on
the api file) and mounts ``router`` at /api/plugins/avatar-map/. A file loaded that way has no package, so the
avatar_map package is loaded here the same way Hermes loads a plugin: a spec rooted at the plugin folder, nothing
added to sys.path. The profile home, config and event bridge are Hermes's own."""
import importlib
import importlib.util
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
PACKAGE = "hermes_plugins_avatar_map_api"


def load_package():
    if PACKAGE in sys.modules:
        return sys.modules[PACKAGE]
    spec = importlib.util.spec_from_file_location(PACKAGE, PLUGIN_DIR / "__init__.py",
                                                  submodule_search_locations=[str(PLUGIN_DIR)])
    module = importlib.util.module_from_spec(spec)
    module.__package__ = PACKAGE
    module.__path__ = [str(PLUGIN_DIR)]
    sys.modules[PACKAGE] = module
    spec.loader.exec_module(module)
    return module


def build(home, config_reader, broadcast, settings_writer=None, settings_unsetter=None, profile=None, profile_note=None):
    package = load_package()
    ops = importlib.import_module(f"{PACKAGE}.ops")
    service_module = importlib.import_module(f"{PACKAGE}.service")
    api = importlib.import_module(f"{PACKAGE}.api")
    # the store is made on first real use (an ack or a state report), never at import, so a locked or absent file
    # can never stop the router from mounting and nothing is written while the feature is off
    path = Path(home) / "avatar-map" / "ops.db"
    chips = importlib.import_module(f"{PACKAGE}.chips")
    build_mod = importlib.import_module(f"{PACKAGE}.build")
    import os
    renderer = chips.live_renderer(config_reader, home, lambda name: os.environ.get(name),
                                   build_mod.child_env_with_key)
    return api.make_router(service_module.MovesService(
        config_reader, lambda: ops.OpStore(path), broadcast,
        settings_writer=settings_writer, settings_unsetter=settings_unsetter,
        profile=profile, profile_note=profile_note, clip_renderer=renderer, store_path=path))


def live():
    """The host is bound to one profile's home (hermes_cli/plugin_host.py:110-111), so Hermes's own config
    writers (what `hermes config set` runs) write that profile's config.yaml; the gateway re-reads it on the
    next call because load_config is cached on the file signature."""
    import hermes_constants
    from hermes_cli import config as hermes_config
    from hermes_cli.config import load_config_readonly
    from hermes_cli.plugin_events import broadcast_plugin_event
    from hermes_constants import get_hermes_home
    # a Hermes without both writers still gets the call doors; the Settings page then says it is read-only
    writer = getattr(hermes_config, "set_config_value", None)
    unsetter = getattr(hermes_config, "unset_config_value", None)
    if writer is None or unsetter is None:
        writer = unsetter = None
    home = get_hermes_home()
    # Hermes's own name for the profile that owns this home ("default" for the root home, never its folder name);
    # a Hermes without that helper keeps the call doors and names the profile from its folder, saying so on the page
    name_for_home = getattr(hermes_constants, "profile_name_for_home", None)
    if name_for_home is None:
        profile, note = Path(home).name, "named from its folder: this Hermes has no hermes_constants.profile_name_for_home"
    else:
        profile, note = name_for_home(home) or "custom", None
    return build(home, load_config_readonly, broadcast_plugin_event, settings_writer=writer, settings_unsetter=unsetter,
                 profile=profile, profile_note=note)


router = live()
