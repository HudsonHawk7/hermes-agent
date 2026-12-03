"""Whether a library folder is a test fixture, and which profiles are companions.

A companion is a profile whose config.yaml sets an explicit companion.slug.
Nothing else makes a companion: a bare avatar_map.library_dir is an agent or
test setting and is never offered to the GM. A path under tests/fixtures, or
fixture: true in library.json, is a test library, and the pane labels it Test
library. The result carries only the profile id and the display name. It never
carries the rest of the config.
"""
from __future__ import annotations

import json
from pathlib import Path

_FIXTURE_PARTS = ("tests", "fixtures")


def is_fixture_path(directory) -> bool:
    parts = [part.lower() for part in Path(str(directory or "")).parts]
    for index in range(len(parts) - 1):
        if parts[index:index + 2] == list(_FIXTURE_PARTS):
            return True
    return False


def marker_in(directory, skin: str = "call") -> bool:
    if not str(directory or "").strip():
        return False
    folder = Path(str(directory))
    if not folder.is_dir():
        return False
    index = folder / skin / "library.json"
    if not index.is_file():
        index = folder / "library.json"
    if not index.is_file():
        return False
    try:
        data = json.loads(index.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and data.get("fixture") is True


def is_test_library(directory, skin: str = "call") -> bool:
    return is_fixture_path(directory) or marker_in(directory, skin)


def read_yaml(path: Path):
    # Hermes ships ruamel, not PyYAML: read through the reader the plugin guide publishes.
    from hermes_yaml import safe_load
    from ruamel.yaml.error import YAMLError
    try:
        data = safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, YAMLError):
        return None
    return data if isinstance(data, dict) else None


def _library_dir(config: dict) -> str:
    avatar = config.get("avatar_map")
    if not isinstance(avatar, dict):
        return ""
    directory = avatar.get("library_dir")
    return directory.strip() if isinstance(directory, str) else ""


def _slug(config: dict) -> str:
    companion = config.get("companion")
    if not isinstance(companion, dict):
        return ""
    slug = companion.get("slug")
    return slug.strip() if isinstance(slug, str) else ""


def _display_name(home: Path, config: dict) -> str:
    meta = read_yaml(home / "profile.yaml") or {}
    shown = meta.get("display_name")
    if isinstance(shown, str) and shown.strip():
        return shown.strip()
    slug = _slug(config)
    return slug or home.name


def list_companions(root) -> list:
    folder = Path(root) if root else None
    if folder is None or not folder.is_dir():
        return []
    rows = []
    for child in sorted(folder.iterdir()):
        if not child.is_dir() or not (child / "config.yaml").is_file():
            continue
        config = read_yaml(child / "config.yaml")
        if not config:
            continue
        if not _slug(config):
            continue
        rows.append({"profile": child.name, "name": _display_name(child, config)})
    return rows


def scope_for(home, root) -> dict:
    home = Path(home)
    config = read_yaml(home / "config.yaml") or {}
    directory = _library_dir(config)
    slug = _slug(config)
    return {
        "profile": home.name,
        "name": _display_name(home, config),
        "choose": not slug,
        "choices": list_companions(root),
        "testLibrary": bool(directory) and is_test_library(directory),
    }
