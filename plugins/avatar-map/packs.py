"""Still packs: a named folder of stills in one look, and the stamp that makes A0.png.

A pack is made in one look. "Use this one" copies that still onto
``<library_dir>/<look>/<set>/anchors/A0.png``. Nothing here calls Sogni; generating
stills is a separate door that must lock her face with ``who``, never identity_reference.
"""
import json
import re
import shutil
from pathlib import Path

from .look import PACKS_FOLDER, display_name, list_skin_ids

PACK_SCHEMA = "force.avatar-map.pack.v1"
STILL_NAME = re.compile(r"^S(\d+)\.(png|jpg|jpeg|webp)$", re.I)


class PackError(Exception):
    """The pack cannot be made, listed, or stamped; the reason is the message."""


def _slug(name):
    text = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return text or "pack"


def packs_dir(root, look):
    return Path(root) / look / PACKS_FOLDER


def pack_path(root, look, pack_id):
    return packs_dir(root, look) / pack_id / "pack.json"


def _read(folder):
    path = folder / "pack.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get("schema") != PACK_SCHEMA:
        return None
    stills = data.get("stills") if isinstance(data.get("stills"), list) else []
    clean = []
    for row in stills:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not isinstance(row.get("file"), str):
            continue
        clean.append({"id": row["id"], "file": row["file"], "name": row.get("name") or row["id"]})
    return {"schema": PACK_SCHEMA, "id": data.get("id") or folder.name, "name": data.get("name") or folder.name,
            "look": data.get("look") or folder.parent.parent.name, "stills": clean}


def _write(root, pack):
    folder = packs_dir(root, pack["look"]) / pack["id"]
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"schema": PACK_SCHEMA, "id": pack["id"], "name": pack["name"], "look": pack["look"],
               "stills": pack["stills"]}
    (folder / "pack.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def list_packs(root, look=None):
    if root is None:
        return []
    out = []
    skins = [look] if look else list_skin_ids(root)
    for skin in skins:
        folder = packs_dir(root, skin)
        if not folder.is_dir():
            continue
        for child in sorted(folder.iterdir(), key=lambda path: path.name.lower()):
            if not child.is_dir():
                continue
            pack = _read(child)
            if pack:
                out.append(pack)
    return out


def make_pack(root, look, name):
    if root is None:
        raise PackError("library_dir is not set")
    if look not in list_skin_ids(root):
        raise PackError(f"No look named {look}")
    title = (name or "").strip() or f"{display_name(look)} pack"
    base = _slug(title)
    folder = packs_dir(root, look)
    pack_id = base
    n = 2
    while (folder / pack_id).exists():
        pack_id = f"{base}-{n}"
        n += 1
    return _write(root, {"id": pack_id, "name": title, "look": look, "stills": []})


def add_still(root, look, pack_id, src):
    """Copy a still into the pack as the next S<n>.png. Does not generate anything."""
    pack = _read(packs_dir(root, look) / pack_id)
    if pack is None:
        raise PackError(f"no pack {pack_id} in {display_name(look)}")
    source = Path(src)
    if not source.is_file():
        raise PackError(f"no still at {source}")
    used = []
    for row in pack["stills"]:
        match = STILL_NAME.match(Path(row["file"]).name)
        if match:
            used.append(int(match.group(1)))
    next_n = (max(used) + 1) if used else 0
    dest_name = f"S{next_n}{source.suffix.lower() or '.png'}"
    dest = packs_dir(root, look) / pack_id / dest_name
    shutil.copy2(source, dest)
    pack["stills"].append({"id": f"S{next_n}", "file": dest_name, "name": source.stem})
    return _write(root, pack)


def pick_anchor(root, look, pack_id, still_id, set_id):
    """Stamp this still as ``<look>/<set>/anchors/A0.png``."""
    if not isinstance(set_id, str) or not set_id.strip():
        raise PackError("a scene set is required")
    pack = _read(packs_dir(root, look) / pack_id)
    if pack is None:
        raise PackError(f"no pack {pack_id} in {display_name(look)}")
    still = next((row for row in pack["stills"] if row["id"] == still_id), None)
    if still is None:
        raise PackError(f"no still {still_id} in {pack['name']}")
    src = packs_dir(root, look) / pack_id / still["file"]
    if not src.is_file():
        raise PackError(f"the still file is missing: {still['file']}")
    dest = Path(root) / look / set_id.strip() / "anchors" / "A0.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return {"ok": True, "look": look, "sceneSet": set_id.strip(), "anchor": str(dest), "still": still_id}
