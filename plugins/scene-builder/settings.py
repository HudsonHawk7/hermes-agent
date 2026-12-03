"""Scene-builder settings: configured per profile, never defaulted (GM 10/15 #574/#575).

Four keys under `scene_builder` in the profile's config.yaml, written there by
`install.py` from `packages.scene_builder.settings`:

    recipes_root    the shared recipe store (JSON)
    md_mirror_root  her own `.md` recipe folder: imported on load, mirrored on save
    results_dir     her renders folder: every clip and its `<clip>.json`
    swatch_root     the shared swatch store

A missing or blank key is a named failure (`scene_builder.<key> is not set in
this profile's config.yaml`) that the pane shows on its Not-set-up screen.
"""
from __future__ import annotations

from pathlib import Path

from .errors import SceneBuilderError
from .force_media_core.settings import SettingsError, require

SECTION = "scene_builder"
KEYS = ("recipes_root", "md_mirror_root", "results_dir", "swatch_root")
NOT_SET_UP = 503


def setting_name(key):
    return f"{SECTION}.{key}"


def read_path(cfg, key):
    """One configured folder as a Path. Blank, missing or non-string is a named error."""
    if key not in KEYS:
        raise SceneBuilderError(500, f"{setting_name(key)} is not a scene_builder setting", field=key)
    try:
        value = require(cfg, setting_name(key), str, lambda text: bool(text.strip()))
    except SettingsError as exc:
        raise SceneBuilderError(NOT_SET_UP, str(exc), field=setting_name(key)) from None
    return Path(value.strip())


class Settings:
    """Lazy reader: each key is read when it is first needed, so one missing key
    only breaks the screens that use it, and names itself when it does."""

    def __init__(self, config_reader):
        if not callable(config_reader):
            raise SceneBuilderError(500, "scene_builder needs a config reader", field="config")
        self._read = config_reader

    def _cfg(self):
        cfg = self._read()
        return cfg if isinstance(cfg, dict) else {}

    def path(self, key):
        return read_path(self._cfg(), key)

    @property
    def recipes_root(self):
        return self.path("recipes_root")

    @property
    def md_mirror_root(self):
        return self.path("md_mirror_root")

    @property
    def results_dir(self):
        return self.path("results_dir")

    @property
    def swatch_root(self):
        return self.path("swatch_root")


def from_paths(**paths):
    """A Settings over fixed folders (tests, tools with explicit roots)."""
    section = {key: str(value) for key, value in paths.items() if value is not None}
    return Settings(lambda: {SECTION: section})
