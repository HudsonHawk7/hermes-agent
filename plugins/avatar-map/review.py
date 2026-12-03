"""Approve or reject one built clip. Pending means built and waiting for the GM.

Approve marks it ready, so the player may use it. Reject marks it rejected and moves the file
to raw/, so the player never plays it. Neither path rebuilds the clip.
"""
import json
import os
from pathlib import Path

from .manifest import LIBRARY_SCHEMA, ManifestError


def approve(skin_dir, set_id, segment_id, words=None):
    """Mark one pending row ready, and tag it with his words when he saved it that way. Does not rebuild."""
    if words is not None and (not isinstance(words, str) or not words.strip()):
        raise ManifestError("words must be what he said")
    folder, path, data, row = _pending_row(skin_dir, set_id, segment_id)
    clip = folder / row["file"]
    if not clip.is_file():
        raise ManifestError(f"segment {segment_id}: file {row['file']} is missing; cannot mark it ready")
    previous_state = row.get("state")
    had_tags = "tags" in row
    previous_tags = dict(row["tags"]) if isinstance(row.get("tags"), dict) else row.get("tags")
    if isinstance(words, str):
        phrase = words.strip()
        tags = row.get("tags")
        if tags is None:
            row["tags"] = tags = {}
        if not isinstance(tags, dict):
            raise ManifestError(f"segment {segment_id}: tags must be a map")
        keywords = [item for item in (tags.get("keywords") or []) if isinstance(item, str)]
        if phrase.casefold() not in {item.casefold() for item in keywords}:
            keywords.append(phrase)
        tags["keywords"] = keywords
        tags["words"] = phrase
    row["state"] = "ready"
    _write(path, data)
    try:
        # added there only when its first base clips are ready; a spark approve does not list the set
        list_when_base_ready(skin_dir, set_id)
    except Exception:
        row["state"] = previous_state
        if had_tags:
            row["tags"] = previous_tags
        elif "tags" in row:
            del row["tags"]
        _write(path, data)
        raise
    return {"ok": True, "state": "ready", "segment": segment_id, "file": row["file"]}


def reject(skin_dir, set_id, segment_id):
    folder, path, data, row = _row(skin_dir, set_id, segment_id)
    if row.get("state") not in ("pending", "ready"):
        raise ManifestError(
            f"segment {segment_id} is {row.get('state')}, not pending or ready — nothing to set aside")
    relative = f"raw/{segment_id}.rejected.mp4"
    dest = folder / relative
    src = folder / row["file"]
    dest.parent.mkdir(exist_ok=True)
    if src.is_file() and src.resolve() != dest.resolve():
        if dest.exists():
            dest.unlink()
        src.replace(dest)
    row["state"] = "rejected"
    row["file"] = relative
    _write(path, data)
    return {"ok": True, "state": "rejected", "segment": segment_id, "file": relative}


def _pending_row(skin_dir, set_id, segment_id):
    folder, path, data, row = _row(skin_dir, set_id, segment_id)
    if row.get("state") != "pending":
        raise ManifestError(
            f"segment {segment_id} is {row.get('state')}, not pending — approve only a clip waiting for the GM")
    return folder, path, data, row


def _row(skin_dir, set_id, segment_id):
    folder = Path(skin_dir) / set_id
    path = folder / "manifest.json"
    if not path.is_file():
        raise ManifestError(f"no set named {set_id}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ManifestError(f"manifest is not valid JSON: {path} ({exc})") from None
    if not isinstance(data, dict):
        raise ManifestError(f"manifest must be a JSON object: {path}")
    rows = data.get("segments")
    if not isinstance(rows, list):
        raise ManifestError(f"manifest segments must be a list: {path}")
    for row in rows:
        if isinstance(row, dict) and row.get("id") == segment_id:
            return folder, path, data, row
    raise ManifestError(f"no segment {segment_id} in {set_id}")


def record_in_library(skin_dir, set_id):
    """One line in the skin's library index. Never removes a line. A bad index is refused, not overwritten."""
    index = Path(skin_dir) / "library.json"
    if index.is_file():
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
        except ValueError:
            raise ManifestError(f"{index}: the library index does not parse — inspect it by hand")
        if not isinstance(data, dict) or data.get("schema") != LIBRARY_SCHEMA or not isinstance(data.get("sceneSets"), list):
            raise ManifestError(f"{index}: not a {LIBRARY_SCHEMA} index — inspect it by hand")
    else:
        data = {"schema": LIBRARY_SCHEMA, "sceneSets": []}
    if set_id not in data["sceneSets"]:
        data["sceneSets"].append(set_id)
        index.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return index


def list_when_base_ready(skin_dir, set_id):
    """Add the set to library.json only when a base clip is ready.

    The line is added there only when its first base clips are ready.
    A pending-only set stays unlisted. A later ready base does not duplicate the line.
    """
    path = Path(skin_dir) / set_id / "manifest.json"
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ManifestError(f"manifest is not valid JSON: {path} ({exc})") from None
    rows = data.get("segments") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ManifestError(f"manifest segments must be a list: {path}")
    ready_base = any(
        isinstance(row, dict) and row.get("kind") == "base" and row.get("state") == "ready"
        for row in rows
    )
    if not ready_base:
        return False
    record_in_library(skin_dir, set_id)
    return True


def _write(path, data):
    """Write the manifest beside itself and swap it in, so a crash never leaves a half file."""
    path = Path(path)
    staging = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    staging.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    try:
        os.replace(staging, path)
    finally:
        if staging.exists():
            staging.unlink()


def _lower_phrase(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.lower()


def feel_gap(tags):
    """A sentence when a ready non-base clip has no emotion, energy or keywords. None when it has them."""
    if not isinstance(tags, dict):
        return "missing emotion, energy, keywords"
    missing = []
    for key in ("emotion", "energy"):
        if not _lower_phrase(tags.get(key)):
            missing.append(key)
    words = tags.get("keywords")
    if not isinstance(words, list) or not words or not all(_lower_phrase(phrase) for phrase in words):
        missing.append("keywords")
    if not missing:
        return None
    return "missing " + ", ".join(missing)


def checked_tags(tags):
    """emotion and energy are lowercase strings, camera is a string, keywords is a list of lowercase phrases
    when it is present. A base clip may omit keywords. A bad shape is refused before any write."""
    if not isinstance(tags, dict):
        raise ManifestError("tags must be an object")
    emotion, energy, camera = tags.get("emotion"), tags.get("energy"), tags.get("camera")
    if not _lower_phrase(emotion):
        raise ManifestError("emotion must be a lowercase string")
    if not _lower_phrase(energy):
        raise ManifestError("energy must be a lowercase string")
    if not isinstance(camera, str) or not camera.strip():
        raise ManifestError("camera must be a string")
    checked = {"emotion": emotion, "energy": energy, "camera": camera}
    if "keywords" not in tags:
        return checked
    words = tags.get("keywords")
    if not isinstance(words, list) or not all(_lower_phrase(phrase) for phrase in words):
        raise ManifestError("keywords must be a list of lowercase phrases")
    checked["keywords"] = list(words)
    return checked


def set_tags(manifest, clip_id, tags):
    """Write feel tags onto one built clip. The check runs first; a refusal leaves the file as it was.
    The write is atomic."""
    path = Path(manifest)
    checked = checked_tags(tags)
    if not path.is_file():
        raise ManifestError(f"no manifest at {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ManifestError(f"manifest is not valid JSON: {path} ({exc})") from None
    rows = data.get("segments") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ManifestError(f"manifest segments must be a list: {path}")
    row = next((item for item in rows if isinstance(item, dict) and item.get("id") == clip_id), None)
    if row is None:
        raise ManifestError(f"no segment {clip_id}")
    row["tags"] = checked
    _write(path, data)
    return {"ok": True, "segment": clip_id, "tags": checked}
