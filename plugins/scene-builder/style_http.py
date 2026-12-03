"""Styles list, one style, save-as-next-version, and the active-style write.

The pane talks only to these functions. They never edit a file that is already
on disk: a save copies into vN+1, and turning a style on writes
`force_media.active_style` through the injected writer.
"""
from __future__ import annotations

import re
import subprocess
from typing import NoReturn

from .force_media_core import styles
from .force_media_core.settings import SettingsError

from .errors import SceneBuilderError

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_EDIT_KEYS = ("always", "avoid", "refuseWords")


def _fail(exc) -> NoReturn:
    status = 503 if styles.ROOT_SETTING in str(exc) else 400
    raise SceneBuilderError(status, str(exc)) from None


def _root(cfg):
    try:
        return styles.styles_root(cfg)
    except SettingsError as exc:
        _fail(exc)


def _active(cfg):
    try:
        return styles.active_id(cfg)
    except SettingsError as exc:
        _fail(exc)


def _style_id(style_id):
    if not isinstance(style_id, str) or not _SAFE_ID.fullmatch(style_id):
        raise SceneBuilderError(400, "style id must be a folder name", field="id")
    return style_id


def _folder(cfg, style_id):
    style_id = _style_id(style_id)
    root = _root(cfg)
    folder = root / style_id
    if not folder.is_dir():
        raise SceneBuilderError(404, f"style {style_id!r} has no folder")
    return style_id, root, folder


def _saved(folder, style_id):
    try:
        return styles.saved_version_map(folder, style_id)
    except SettingsError as exc:
        _fail(exc)


def _phrase_texts(value):
    """The pane still shows refuse words as strings. Kind stays on the file."""
    out = []
    for item in value or []:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
            out.append(item["text"].strip())
    return out


def _rules(doc):
    return {
        "version": doc.get("version"),
        "name": doc.get("name"),
        "look": doc.get("look"),
        "savedAt": doc.get("savedAt"),
        "savedBy": doc.get("savedBy"),
        "always": doc.get("always") or [],
        "avoid": doc.get("avoid") or [],
        "refuseWords": _phrase_texts(doc.get("refuseWords")),
    }


def _snapshot(folder):
    return {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}


def _unchanged(folder, prior, written):
    for name, raw in prior.items():
        path = folder / name
        if not path.is_file() or path.read_bytes() != raw:
            raise SceneBuilderError(500, f"save changed {name}, which was already on disk")
    if written in prior:
        raise SceneBuilderError(500, f"save rewrote {written}")


def list_payload(cfg):
    root = _root(cfg)
    active = _active(cfg)
    tiles = []
    try:
        rows = styles.list_styles(root)
    except SettingsError as exc:
        _fail(exc)
    for row in rows:
        style_id = row["id"]
        folder = root / style_id
        found = _saved(folder, style_id) if folder.is_dir() else {}
        if found:
            doc = found[max(found)][1]
            tiles.append({
                "id": style_id,
                "name": doc.get("name") or style_id,
                "status": "saved",
                "version": max(found),
                "look": doc.get("look"),
                "active": style_id == active,
            })
        for draft in row["drafts"]:
            path = folder / f"draft-r{draft['revision']}.json"
            doc = {}
            if path.is_file():
                try:
                    doc = styles._read_json(path)
                except SettingsError as exc:
                    _fail(exc)
            tiles.append({
                "id": style_id,
                "name": doc.get("name") or style_id,
                "status": "draft",
                "revision": draft["revision"],
                "look": doc.get("look"),
                "active": False,
            })
    named_miss = active is not None and not any(
        tile["id"] == active and tile["status"] == "saved" for tile in tiles
    )
    return {
        "styles": tiles,
        "activeStyle": active,
        "off": styles.OFF_LINE if active is None else None,
        "error": (
            f"{styles.OFF_SETTING} {active!r} has no saved style in this list"
            if named_miss else None
        ),
    }


def detail_payload(cfg, style_id):
    style_id, _root_path, folder = _folder(cfg, style_id)
    found = _saved(folder, style_id)
    active = _active(cfg)
    drafts = []
    for path in sorted(folder.glob("draft-r*.json")):
        if not path.is_file():
            continue
        try:
            doc = styles._read_json(path)
            revision = styles._draft_revision(path)
        except SettingsError as exc:
            _fail(exc)
        drafts.append({"revision": revision, "name": doc.get("name"), "look": doc.get("look")})
    if not found and not drafts:
        raise SceneBuilderError(404, f"style {style_id!r} has no style file")
    current = _rules(found[max(found)][1]) if found else None
    from .style_draft import latest_view
    return {
        "id": style_id,
        "active": style_id == active,
        "off": styles.OFF_LINE if active is None else None,
        "current": current,
        "versions": [_rules(found[version][1]) for version in sorted(found)],
        "drafts": drafts,
        "draft": latest_view(folder),
    }


def _always_lines(value):
    if not isinstance(value, list):
        raise SceneBuilderError(400, "always must be a list of lines", field="always")
    out = []
    for row in value:
        source = None
        if isinstance(row, str):
            text = row
        elif isinstance(row, dict):
            text = row.get("text")
            source = row.get("source")
            if source is not None and not isinstance(source, str):
                raise SceneBuilderError(400, "an always line source must be text or null", field="always")
        else:
            raise SceneBuilderError(400, "an always line must be text", field="always")
        if not isinstance(text, str) or not text.strip():
            raise SceneBuilderError(400, "an always line is empty", field="always")
        item = {"text": text.strip()}
        if isinstance(source, str) and source.strip():
            item["source"] = source.strip()
        if isinstance(row, dict) and row.get("kind") is not None:
            kind = row.get("kind")
            if kind not in ("picture", "video", "both"):
                raise SceneBuilderError(400, "an always line kind must be picture, video, or both", field="always")
            item["kind"] = kind
        out.append(item)
    return out


def _phrases(value, field):
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise SceneBuilderError(400, f"{field} must be a list of phrases", field=field)
    return [item.strip() for item in value]


def save_next(cfg, style_id, body):
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    if body.get("status") == "draft" or body.get("fromRevision") is not None:
        raise SceneBuilderError(400, "save_next cannot write a draft", field="status")
    saved_by = body.get("savedBy")
    if not isinstance(saved_by, str) or not saved_by.strip():
        raise SceneBuilderError(400, "savedBy is required (the GM tap)", field="savedBy")
    has_from = body.get("fromVersion") is not None
    edit_keys = [key for key in _EDIT_KEYS if key in body]
    if has_from and edit_keys:
        raise SceneBuilderError(400, "send fromVersion or an edit, not both")
    if not has_from and not edit_keys:
        raise SceneBuilderError(400, "send fromVersion or an edit")
    style_id, root, folder = _folder(cfg, style_id)
    found = _saved(folder, style_id)
    if not found:
        raise SceneBuilderError(400, f"style {style_id!r} has no saved version to copy")
    if has_from:
        version = body["fromVersion"]
        if not isinstance(version, int) or version not in found:
            raise SceneBuilderError(404, f"style {style_id!r} has no v{version}", field="fromVersion")
        source = found[version][1]
    else:
        source = dict(found[max(found)][1])
        if "always" in body:
            source["always"] = _always_lines(body["always"])
        if "avoid" in body:
            source["avoid"] = _phrases(body["avoid"], "avoid")
        if "refuseWords" in body:
            source["refuseWords"] = _phrases(body["refuseWords"], "refuseWords")
    prior = _snapshot(folder)
    try:
        written = styles.save_version(root, source, saved_by.strip())
    except SettingsError as exc:
        _fail(exc)
    _unchanged(folder, prior, written.name)
    return {"id": style_id, "version": max(found) + 1, "saved": written.name}


def set_active(cfg, body, writer):
    if not isinstance(body, dict) or "id" not in body:
        raise SceneBuilderError(400, "active style needs id (a style id, or null to turn it off)", field="id")
    style_id = body["id"]
    if style_id is not None:
        style_id = _style_id(style_id)
        _style, _root_path, folder = _folder(cfg, style_id)
        if not _saved(folder, style_id):
            raise SceneBuilderError(400, f"style {style_id!r} has no saved version")
    if writer is None:
        raise SceneBuilderError(503, "active style writer is not wired")
    try:
        writer(style_id)
    except SceneBuilderError:
        raise
    except Exception as exc:
        raise SceneBuilderError(500, f"could not write {styles.OFF_SETTING}: {exc}") from None
    return {
        "activeStyle": style_id,
        "off": styles.OFF_LINE if style_id is None else None,
    }


def hermes_active_writer(style_id, runner=None):
    """Write force_media.active_style through `hermes config set`. Tests pass runner."""
    value = "null" if style_id is None else style_id
    if not isinstance(value, str) or not value.strip():
        raise SceneBuilderError(400, f"{styles.OFF_SETTING} must be a style id or null")
    argv = ["hermes", "config", "set", styles.OFF_SETTING, value]

    def _run(cmd):
        return subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=30)

    completed = (runner or _run)(argv)
    code = getattr(completed, "returncode", 0)
    if code:
        detail = (getattr(completed, "stderr", "") or getattr(completed, "stdout", "") or "hermes config set failed")
        line = str(detail).strip().splitlines()[-1]
        raise SceneBuilderError(500, f"could not write {styles.OFF_SETTING}: {line}")
    return argv


def post_draft(cfg, body):
    from .style_draft import create_or_revise
    return create_or_revise(cfg, body)


def post_feedback(cfg, style_id, body):
    from .style_draft import record_feedback
    return record_feedback(cfg, style_id, body)


def post_take(cfg, style_id, body, quote_fn, measured=False):
    from .style_draft import quote_take
    return quote_take(cfg, style_id, body, quote_fn, measured=measured)


def save_draft(cfg, style_id, body):
    from .style_draft import save_from_draft
    return save_from_draft(cfg, style_id, body)
