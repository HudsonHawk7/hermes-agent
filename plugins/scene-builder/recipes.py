"""JSON recipe store + .md mirror.

The pinned H3 mix is seeded when the JSON is absent and is never overwritten. Import of
``*.md`` files is hash-checked and skips any id that already has JSON. ``recipe_save``
writes both files. Tests pass temp dirs; they never write into a companion recipe folder.

The store, the .md mirror and the swatch folder are profile settings
(`scene_builder.recipes_root`, `.md_mirror_root`, `.swatch_root`; see
`settings.py`). This module never names a folder of its own.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .errors import SceneBuilderError
from .options import FILE_NAME as CATALOG_FILE_NAME

# The one-touch catalog shares recipes_root but is not a recipe; the recipe glob skips it.
CATALOG_STEM = Path(CATALOG_FILE_NAME).stem

PINNED_ID = "judsons-h3-mix"
PINNED_NAME = "H3 mix"
SCHEMA = "force.recipe.v2"
SEED_SAVED_AT = "2026-11-04T00:00:00+00:00"

H3_LORA_MYSTIC = "h3-mystic-xxx-v5"
H3_LORA_MOTION = "h3-better-motion"
H3_LORA_VBVR = "h3-vbvr-video-reasoning"

PINNED_LORAS = (
    {"id": H3_LORA_MYSTIC, "name": "Mystic X v5", "strength": 0.5, "nsfw": False},
    {"id": H3_LORA_MOTION, "name": "Better Motion", "strength": 0.6, "nsfw": False},
    {"id": H3_LORA_VBVR, "name": "VBVR Video Reasoning", "strength": 0.8, "nsfw": False},
)

PINNED_ENGINE = {
    "provider": "sogni",
    "family": "minimax-h3",
    "mode": "i2v",
    "model": "minimax-h3-i2v",
    "modelIds": {
        "i2v": "minimax-h3-i2v",
        "t2v": "minimax-h3-t2v",
        "r2v": "minimax-h3-r2v-balanced",
        "flf2v": "minimax-h3-flf2v",
    },
    "t2vModel": "minimax-h3-t2v",
    "r2vModel": "minimax-h3-r2v-balanced",
    "flf2vModel": "minimax-h3-flf2v",
    "loras": [dict(item) for item in PINNED_LORAS],
    "filter": False,
    "noFilter": True,
    "clipSeconds": 10,
    "seconds": 10,
    "size": {"portrait": [768, 1344], "landscape": [1344, 768]},
    "audio": "stereo",
    "promptStyle": None,
    "promptRules": [
        "his rules live in the active style (force_media.active_style), not in this recipe"
    ],
}


def engine_model(engine):
    if not isinstance(engine, dict):
        return ""
    model = str(engine.get("model") or "").strip()
    if model:
        return model
    mode = str(engine.get("mode") or "").strip()
    ids = engine.get("modelIds")
    if not isinstance(ids, dict):
        ids = {}
    return str(ids.get(mode) or "").strip()


def pinned_recipe():
    return {
        "schema": SCHEMA,
        "id": PINNED_ID,
        "name": PINNED_NAME,
        "pinned": True,
        "readOnly": True,
        "kind": "video",
        "lookId": "real",
        "engine": json.loads(json.dumps(PINNED_ENGINE)),
        "swatch": None,
        "savedAt": SEED_SAVED_AT,
        "savedBy": "system",
    }


def _json_path(store_root, rec_id):
    return Path(store_root) / f"{rec_id}.json"


def _md_path(mirror_root, rec_id):
    return Path(mirror_root) / f"{rec_id}.md"


def _write_json(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(record, indent=2, sort_keys=False) + "\n"
    path.write_text(text, encoding="utf-8")


def load_recipe(store_root, rec_id):
    path = _json_path(store_root, rec_id)
    if not path.is_file():
        raise SceneBuilderError(404, f"recipe {rec_id} is not in the store", field="id")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SceneBuilderError(500, f"recipe {rec_id} is not valid JSON") from exc
    if not isinstance(data, dict) or not data.get("id"):
        raise SceneBuilderError(500, f"recipe {rec_id} is not a typed object")
    return data


def seed_pinned(store_root):
    """Write his mix only when the JSON is absent. Never overwrites."""
    store_root = Path(store_root)
    store_root.mkdir(parents=True, exist_ok=True)
    path = _json_path(store_root, PINNED_ID)
    if path.is_file():
        return load_recipe(store_root, PINNED_ID)
    record = pinned_recipe()
    _write_json(path, record)
    return record


def list_recipes(store_root):
    store_root = Path(store_root)
    seed_pinned(store_root)
    records = []
    for path in sorted(store_root.glob("*.json")):
        if path.stem == CATALOG_STEM:
            continue  # options.json is the chip catalog, never a recipe
        try:
            records.append(load_recipe(store_root, path.stem))
        except SceneBuilderError:
            raise
    records.sort(key=lambda rec: (0 if rec.get("pinned") else 1, rec.get("name") or rec.get("id") or ""))
    return records


def recipe_to_md(record):
    engine = record.get("engine") or {}
    loras = engine.get("loras") or []
    lines = [
        f"# {record.get('name') or record.get('id')}",
        "",
        f"- **Id:** `{record.get('id')}`",
        f"- **Kind:** {record.get('kind') or 'video'}",
        f"- **Look id:** `{record.get('lookId') or ''}`".rstrip("`"),
        f"- **Engine:** {engine.get('provider') or 'sogni'} `{engine.get('model') or ''}`",
        f"- **Seconds:** {engine.get('seconds')}",
        "- **LoRAs:**",
    ]
    if record.get("lookId"):
        lines[4] = f"- **Look id:** `{record.get('lookId')}`"
    else:
        lines[4] = "- **Look id:** (none)"
    if not loras:
        lines.append("  - (none)")
    for item in loras:
        lid = item.get("id") or ""
        name = item.get("name") or lid
        strength = item.get("strength")
        lines.append(f"  - `{lid}` ({name}) @ **{strength}**")
    if record.get("pinned"):
        lines.append("- **Pinned:** read-only")
    lines.append("")
    return "\n".join(lines)


def save_recipe(body, store_root, mirror_root):
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "recipe body must be an object")
    rec_id = str(body.get("id") or "").strip()
    if not rec_id:
        raise SceneBuilderError(400, "missing required field: id", field="id")
    if rec_id == PINNED_ID or body.get("pinned") or body.get("readOnly"):
        raise SceneBuilderError(409, f"{PINNED_NAME} is pinned read-only", field="id")
    if rec_id == CATALOG_STEM:
        raise SceneBuilderError(409, f"{CATALOG_FILE_NAME} is the options catalog, not a recipe id", field="id")
    existing = _json_path(store_root, rec_id)
    if existing.is_file():
        raise SceneBuilderError(409, f"recipe {rec_id} already exists (never overwrites)", field="id")
    name = str(body.get("name") or "").strip()
    if not name:
        raise SceneBuilderError(400, "missing required field: name", field="name")
    engine = body.get("engine")
    if not isinstance(engine, dict) or not engine_model(engine):
        raise SceneBuilderError(400, "missing required field: engine.model", field="engine")
    record = {
        "schema": SCHEMA,
        "id": rec_id,
        "name": name,
        "pinned": False,
        "readOnly": False,
        "kind": str(body.get("kind") or "video").strip() or "video",
        "lookId": body.get("lookId"),
        "engine": engine,
        "scene": body.get("scene") if isinstance(body.get("scene"), dict) else None,
        "swatch": body.get("swatch"),
        "savedAt": datetime.now(timezone.utc).isoformat(),
        "savedBy": str(body.get("savedBy") or "scene-builder").strip() or "scene-builder",
    }
    _write_json(_json_path(store_root, rec_id), record)
    mirror = Path(mirror_root)
    mirror.mkdir(parents=True, exist_ok=True)
    _md_path(mirror, rec_id).write_text(recipe_to_md(record), encoding="utf-8")
    return record


recipe_save = save_recipe


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _between_backticks(line):
    start = line.find("`")
    if start < 0:
        return ""
    end = line.find("`", start + 1)
    if end < 0:
        return ""
    return line[start + 1:end].strip()


def _strength_after_at(line):
    if "@" not in line:
        return None
    tail = line.split("@", 1)[1]
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", tail)
    if not match:
        return None
    return round(float(match.group(1)), 3)


def parse_recipe_md(text, filename):
    rec_id = Path(filename).stem.strip()
    if not rec_id:
        raise SceneBuilderError(400, "recipe md filename has no id")
    name = rec_id
    kind = "video"
    look_id = None
    model = None
    t2v = r2v = flf2v = None
    seconds = None
    loras = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("# "):
            name = line[2:].strip() or name
            continue
        lower = line.lower()
        if lower.startswith("- **kind:**"):
            kind = line.split(":", 1)[1].strip().strip("*").strip() or kind
        elif lower.startswith("- **look id:**"):
            look_id = _between_backticks(line) or None
        elif "i2v" in lower and "`" in line:
            model = _between_backticks(line) or model
        elif "t2v" in lower and "`" in line:
            t2v = _between_backticks(line) or t2v
        elif "r2v" in lower and "`" in line:
            r2v = _between_backticks(line) or r2v
        elif "flf2v" in lower and "`" in line:
            flf2v = _between_backticks(line) or flf2v
        elif lower.startswith("- **seconds:**") or lower.startswith("- **duration:**") or "length:" in lower:
            match = re.search(r"([0-9]+)\s*second", lower)
            if not match:
                match = re.search(r"([0-9]+)", line.split(":", 1)[-1])
            if match:
                seconds = int(match.group(1))
        elif "`" in line and (
            "lora" in lower or "@" in line or re.match(r"^\d+\.", line)
        ):
            lid = _between_backticks(line)
            if not lid or lid.startswith("minimax-"):
                continue
            strength = _strength_after_at(line)
            if strength is None:
                match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*$", line)
                if match:
                    strength = round(float(match.group(1)), 3)
            if lid and strength is not None:
                lora_name = lid
                paren = line.find("(")
                close = line.find(")", paren + 1) if paren >= 0 else -1
                if paren >= 0 and close > paren:
                    lora_name = line[paren + 1:close].strip() or lid
                loras.append({"id": lid, "name": lora_name, "strength": strength})
    if not model:
        raise SceneBuilderError(400, f"could not parse engine.model from {filename}")
    engine = {
        "provider": "sogni",
        "model": model,
        "t2vModel": t2v,
        "r2vModel": r2v,
        "flf2vModel": flf2v,
        "loras": loras,
        "seconds": seconds if seconds is not None else 10,
    }
    pinned = rec_id == PINNED_ID
    return {
        "schema": SCHEMA,
        "id": rec_id,
        "name": name,
        "pinned": pinned,
        "readOnly": pinned,
        "kind": kind or "video",
        "lookId": look_id,
        "engine": engine,
        "swatch": None,
        "savedBy": "import",
    }


def import_md_folder(src, store_root):
    """Hash-checked import. Never overwrites JSON that is already there."""
    src = Path(src)
    store_root = Path(store_root)
    store_root.mkdir(parents=True, exist_ok=True)
    if not src.is_dir():
        raise SceneBuilderError(400, f"import folder is not a directory: {src}", field="from")
    imported = []
    skipped = []
    for path in sorted(src.glob("*.md")):
        digest = sha256_file(path)
        try:
            record = parse_recipe_md(path.read_text(encoding="utf-8"), path.name)
        except SceneBuilderError as exc:
            skipped.append({"id": path.stem, "reason": str(exc), "sourceHash": digest})
            continue
        rec_id = record["id"]
        dest = _json_path(store_root, rec_id)
        if dest.is_file():
            try:
                current = load_recipe(store_root, rec_id)
            except SceneBuilderError:
                skipped.append({"id": rec_id, "reason": "already exists (never overwrites)", "sourceHash": digest})
                continue
            same = current.get("sourceHash") == digest
            reason = "already imported (same hash)" if same else "already exists (never overwrites)"
            skipped.append({"id": rec_id, "reason": reason, "sourceHash": digest})
            continue
        record["sourceHash"] = digest
        record["importedFrom"] = path.name
        record["savedAt"] = datetime.now(timezone.utc).isoformat()
        if rec_id == PINNED_ID:
            # Keep the pinned engine as the PR 211 seed, not a scrape of drifting md.
            seeded = pinned_recipe()
            seeded["sourceHash"] = digest
            seeded["importedFrom"] = path.name
            record = seeded
        _write_json(dest, record)
        imported.append({"id": rec_id, "sourceHash": digest})
    return {"imported": imported, "skipped": skipped}
