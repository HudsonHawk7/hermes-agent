"""The one-touch options catalog: chips per group in ``<recipes_root>/options.json``.

``Custom…`` on a group appends a label here, so the next tap finds it. The package ships
``options.starter.json`` (the mockup's examples) that install seeds into a fresh store; it is
content, not a behaviour default. A missing catalog is a named 503 naming the setting the store lives
under (``scene_builder.recipes_root``) and the file by name, never its path: the pane prints this line.
"""
from __future__ import annotations

import json
from pathlib import Path

from .errors import SceneBuilderError

FILE_NAME = "options.json"
# The setting the store (and so this file) lives under; the screen names it, never the folder path.
STORE_SETTING = "scene_builder.recipes_root"
STARTER = Path(__file__).resolve().parent / "options.starter.json"
# Frame (portrait/landscape) comes from the recipe engine's size table, not from here.
GROUPS = ("place", "outfit", "action", "camera", "light", "mood")
MAX_LABEL = 60
MAX_PER_GROUP = 80
NOT_SET_UP = 503


def catalog_path(store_root):
    return Path(store_root) / FILE_NAME


def starter_catalog():
    return json.loads(STARTER.read_text(encoding="utf-8"))


def seed_starter(store_root):
    """Write the starter catalog only when the file is absent. Never overwrites a store she has grown."""
    path = catalog_path(store_root)
    if path.is_file():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, starter_catalog())
    return True


def _write(path, catalog):
    path.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _valid(catalog):
    groups = catalog.get("groups") if isinstance(catalog, dict) else None
    if not isinstance(groups, dict):
        raise SceneBuilderError(500, f"the options catalog {FILE_NAME} in {STORE_SETTING} needs a groups object",
                                field="options")
    out = {}
    for group in GROUPS:
        labels = groups.get(group, [])
        if not isinstance(labels, list) or any(not isinstance(item, str) for item in labels):
            raise SceneBuilderError(500, f"the options catalog {FILE_NAME} in {STORE_SETTING} group {group} must be a "
                                         f"list of strings", field=f"options.{group}")
        out[group] = [item.strip() for item in labels if item.strip()]
    return {"version": 1, "groups": out}


def load_catalog(store_root):
    path = catalog_path(store_root)
    if not path.is_file():
        raise SceneBuilderError(NOT_SET_UP, f"the options catalog {FILE_NAME} is missing from {STORE_SETTING} "
                                            f"(install seeds it from {STARTER.name})", field="options")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise SceneBuilderError(500, f"the options catalog {FILE_NAME} in {STORE_SETTING} is not valid JSON: {exc}",
                                field="options") from None
    return _valid(raw)


def clean_label(label):
    text = " ".join(str(label if label is not None else "").split())
    if not text:
        raise SceneBuilderError(400, "missing required field: label", field="label")
    if len(text) > MAX_LABEL:
        raise SceneBuilderError(400, f"label must be {MAX_LABEL} characters or fewer", field="label")
    return text


def add_option(store_root, group, label):
    """Append ``label`` to ``group``; a label already there (case-insensitive) is answered, not duplicated."""
    name = str(group or "").strip().lower()
    if name not in GROUPS:
        raise SceneBuilderError(400, f"group must be one of {', '.join(GROUPS)}", field="group")
    text = clean_label(label)
    catalog = load_catalog(store_root)
    labels = catalog["groups"][name]
    for existing in labels:
        if existing.lower() == text.lower():
            return {"group": name, "label": existing, "added": False, "options": list(labels)}
    if len(labels) >= MAX_PER_GROUP:
        raise SceneBuilderError(400, f"group {name} already holds {MAX_PER_GROUP} options", field="group")
    labels.append(text)
    _write(catalog_path(store_root), catalog)
    return {"group": name, "label": text, "added": True, "options": list(labels)}
