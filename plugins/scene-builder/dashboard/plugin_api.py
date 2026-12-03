"""Hermes imports this file BY PATH and mounts ``router`` at /api/plugins/scene-builder/.

The router reads every folder from the profile's config.yaml
(`scene_builder.recipes_root`, `.md_mirror_root`, `.results_dir`, `.swatch_root`)
through hermes' own read-only config loader, the way avatar_map does.
"""
import importlib
import importlib.util
import os
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
PACKAGE = "hermes_plugins_scene_builder_api"


def load_package():
    if PACKAGE in sys.modules:
        return sys.modules[PACKAGE]
    spec = importlib.util.spec_from_file_location(
        PACKAGE, PLUGIN_DIR / "__init__.py", submodule_search_locations=[str(PLUGIN_DIR)]
    )
    module = importlib.util.module_from_spec(spec)
    module.__package__ = PACKAGE
    module.__path__ = [str(PLUGIN_DIR)]
    sys.modules[PACKAGE] = module
    spec.loader.exec_module(module)
    return module


def config_reader():
    from hermes_cli.config import load_config_readonly

    return load_config_readonly()


def hermes_profile():
    """``(home, read_secret, child_env)`` for the CLI cost estimate, the way force_media_core.render builds
    them: this profile's home from HERMES_HOME and secrets from its own scope only. None when HERMES_HOME
    is unset (the quote then names that no key is wired)."""
    home_text = os.environ.get("HERMES_HOME", "").strip()
    if not home_text:
        return None
    home = Path(home_text)
    from agent.secret_scope import build_profile_secret_scope
    from tools.environments.local import build_subprocess_env

    load_package()
    sogni = importlib.import_module(f"{PACKAGE}.force_media_core.sogni")
    secrets = build_profile_secret_scope(home)

    def child_env(key):
        return sogni.child_environment(build_subprocess_env(scrub_secrets=True, strip_launch_profile=True), home, key)

    return str(home), (lambda name: secrets.get(name, "")), child_env


def build():
    load_package()
    api = importlib.import_module(f"{PACKAGE}.api")
    style_http = importlib.import_module(f"{PACKAGE}.style_http")
    return api.make_router(
        config_reader, hermes_profile(), active_style_writer=style_http.hermes_active_writer
    )


router = build()
