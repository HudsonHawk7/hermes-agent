"""The bundled Force panes read YAML through Hermes's own reader, never PyYAML.

Hermes does not declare PyYAML: ``hermes_yaml`` reads through ruamel (a declared dependency) and
the plugin guide says to import ``hermes_yaml.safe_load``. scene-builder, avatar-map and
temple_guard used to ``import yaml`` inside their config readers, which only worked while the
environment happened to have PyYAML installed; a Hyperdrive slot built with a clean interpreter
lost their settings.

These tests block ``yaml`` the way such an interpreter does, import each module, and read a real
config file through it.
"""
from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "plugins"
PANES = ("scene-builder", "avatar-map")


@pytest.fixture()
def no_pyyaml(monkeypatch):
    """Make ``import yaml`` fail, the way an interpreter without PyYAML does."""

    class _NoPyYAML:
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "yaml" or fullname.startswith("yaml."):
                raise ImportError(f"No module named {fullname!r}: PyYAML is not installed")
            return None

    for name in [loaded for loaded in sys.modules if loaded == "yaml" or loaded.startswith("yaml.")]:
        monkeypatch.delitem(sys.modules, name, raising=False)
    finder = _NoPyYAML()
    sys.meta_path.insert(0, finder)
    try:
        yield
    finally:
        sys.meta_path.remove(finder)


def _load_by_path(name: str, path: Path):
    """Import a plugin module that lives in a hyphenated package dir (never importable by name)."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("pane", PANES)
def test_library_kind_reads_a_profile_config_without_pyyaml(no_pyyaml, tmp_path, pane):
    library_kind = _load_by_path(f"_no_pyyaml_{pane.replace('-', '_')}_library_kind",
                                 PLUGINS / pane / "library_kind.py")
    home = tmp_path / "nova"
    home.mkdir()
    config = home / "config.yaml"
    config.write_text("companion:\n  slug: nova\n", encoding="utf-8")

    assert library_kind.read_yaml(config) == {"companion": {"slug": "nova"}}
    assert library_kind.scope_for(home, None) == {
        "profile": "nova",
        "name": "nova",
        "choose": False,
        "choices": [],
        "testLibrary": False,
    }

    broken = home / "broken.yaml"
    broken.write_text("companion: [\n", encoding="utf-8")
    assert library_kind.read_yaml(broken) is None
    assert library_kind.read_yaml(home / "missing.yaml") is None


def test_temple_guard_reads_its_section_without_pyyaml(no_pyyaml, tmp_path, monkeypatch):
    module_name = "plugins.temple_guard.settings"
    monkeypatch.delitem(sys.modules, module_name, raising=False)
    settings = importlib.import_module(module_name)

    config = tmp_path / "config.yaml"
    config.write_text("templeguard:\n  egress_allow: ask\n", encoding="utf-8")
    settings.set_config_path(config)
    try:
        assert settings.raw_section() == {"egress_allow": "ask"}
        assert settings.snapshot()["egress"] == "ask"
    finally:
        settings.set_config_path(None)
        settings._invalidate()
