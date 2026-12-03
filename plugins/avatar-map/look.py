"""Looks (skins) under ``library_dir``: Anime first as a library, never as a default.

A look is a folder name (``anime``, ``call``, and any later skin). The call never
writes one on its own. Missing pick → the dropdown reads "Pick a look"; the stage
stays empty. A skin with no ready rest clip is listed, disabled, with a reason.
"""
from pathlib import Path

KNOWN_LOOKS = (("anime", "Anime"), ("call", "Realistic"))
NO_CLIPS_YET = "no clips yet: make a still pack in this look"
PICK_A_LOOK = "Pick a look"
PICKED_KEY = "picked_look"
PACKS_FOLDER = "packs"


class LookRefused(Exception):
    """The pick or the mid-call switch cannot happen; the reason is the message."""


def display_name(skin_id):
    if not isinstance(skin_id, str) or not skin_id:
        return PICK_A_LOOK
    for key, name in KNOWN_LOOKS:
        if key == skin_id:
            return name
    return skin_id.replace("-", " ").replace("_", " ").title()


def list_skin_ids(root):
    """Anime and Realistic always, then any other skin folder under library_dir."""
    ids = [key for key, _ in KNOWN_LOOKS]
    if root is None:
        return ids
    folder = Path(root)
    if not folder.is_dir():
        return ids
    extra = []
    for child in sorted(folder.iterdir(), key=lambda path: path.name.lower()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if child.name in ids or child.name == PACKS_FOLDER:
            continue
        extra.append(child.name)
    return ids + extra


def skin_ready(root, skin_id):
    """True only when that skin has a library.json and at least one ready rest clip."""
    if root is None or not isinstance(skin_id, str) or not skin_id:
        return False
    from .manifest import ManifestError, load_library

    library_json = Path(root) / skin_id / "library.json"
    if not library_json.is_file():
        return False
    try:
        library = load_library(Path(root), skin_id, problems={})
    except (ManifestError, OSError, ValueError):
        return False
    for scene in library.sets.values():
        if any(segment.kind == "base" and segment.state == "ready" for segment in scene.segments.values()):
            return True
    return False


def looks(root, picked=None):
    """The dropdown payload. ``picked`` is echoed only when it is a known id; never substituted."""
    rows = []
    for skin_id in list_skin_ids(root):
        ready = skin_ready(root, skin_id)
        rows.append({"id": skin_id, "name": display_name(skin_id), "ready": ready,
                     "reason": None if ready else NO_CLIPS_YET})
    known = {row["id"] for row in rows}
    echoed = picked if isinstance(picked, str) and picked in known else None
    return {"looks": rows, "picked": echoed}


def read_picked(store):
    """NULL when nothing was ever picked. Never invents ``call`` or ``anime``."""
    if store is None:
        return None
    payload = store.get_payload(PICKED_KEY)
    return payload if isinstance(payload, str) and payload else None


def write_picked(store, look):
    """The only writer. Callers must have already accepted the id."""
    if store is None:
        raise LookRefused("no store to remember a look")
    if not isinstance(look, str) or not look.strip():
        raise LookRefused(PICK_A_LOOK)
    store.set_payload(PICKED_KEY, look.strip())
    return look.strip()


def pick_look(store, root, look):
    """Persist an explicit pick. Unknown ids are refused and nothing is written."""
    if not isinstance(look, str) or not look.strip():
        raise LookRefused(PICK_A_LOOK)
    look = look.strip()
    if look not in list_skin_ids(root):
        raise LookRefused(f"No look named {look}")
    if not skin_ready(root, look):
        raise LookRefused(NO_CLIPS_YET)
    write_picked(store, look)
    return looks(root, look)


def same_set_on_look(root, look, set_id):
    """Mid-call switch: the other skin must already have this scene set with a rest clip."""
    if look not in list_skin_ids(root):
        raise LookRefused(f"No look named {look}")
    if not skin_ready(root, look):
        raise LookRefused(NO_CLIPS_YET)
    from .manifest import ManifestError, load_library

    try:
        library = load_library(Path(root), look, problems={})
    except (ManifestError, OSError, ValueError) as exc:
        raise LookRefused(NO_CLIPS_YET) from exc
    scene = library.sets.get(set_id)
    if scene is None:
        raise LookRefused(f"{display_name(look)} has no {set_id}")
    if not any(segment.kind == "base" and segment.state == "ready" for segment in scene.segments.values()):
        raise LookRefused(f"{display_name(look)} has no rest clip on {scene.name}")
    return {"ok": True, "look": look, "sceneSet": set_id}


def selected_look(stored):
    """Never default. None / empty → the red placeholder."""
    return stored if isinstance(stored, str) and stored else None
