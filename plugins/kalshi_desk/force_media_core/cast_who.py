"""Shared cast → picture-tool ``who`` mapping (Hera Send imports this file too).

Face files live under ``<cast_root>/<characterId>/<n>.ext`` (lowest n). Guests are
out of scope for ``who``. Pairs stay out of the live advertised enum until the GM
sight-judges the two-face spike; the mapper still understands ``me_and_him``.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .cast_roster import ANCHOR_POLICY
from .cast_roster import DISPLAY_NAMES
from .cast_roster import IN_SCOPE
from .cast_roster import IN_SCOPE_IDS
from .local_pictures import IMAGE_TYPES
from .local_pictures import PictureRefused

# Daily-chat cast members the picture tool may name. Guests never join this set.
# The roster itself is data: cast_roster.json beside this module.
MANIFEST_NAME = "manifest.json"
_CHAR_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def _norm_id(value):
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    return text or None


def _list_face_files(cast_root, character_id):
    folder = Path(cast_root) / character_id
    if not folder.is_dir():
        return []
    faces = []
    for path in folder.iterdir():
        if not path.is_file():
            continue
        if path.suffix.lower() not in IMAGE_TYPES:
            continue
        if not path.stem.isdigit():
            continue
        faces.append((int(path.stem), path))
    faces.sort(key=lambda item: item[0])
    return [path for _, path in faces]


def _read_manifest(cast_root):
    """The cast's manifest object, or None when the file is absent.

    An unreadable or corrupt file is never treated as 'no entry': the chat path would skip the
    identity-anchor check while still serving faces from disk.
    """
    path = Path(cast_root) / MANIFEST_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        raise PictureRefused(f"cast manifest {path} is unreadable: {exc}") from None
    if not isinstance(data, dict):
        raise PictureRefused(f"cast manifest {path} is not an object")
    return data


def _manifest_character_ids(cast_root):
    data = _read_manifest(cast_root)
    if data is None:
        return set()
    found = set()
    for entry in data.get("characters") or []:
        if not isinstance(entry, dict):
            continue
        cid = _norm_id(entry.get("characterId"))
        if cid and _CHAR_ID.match(cid):
            found.add(cid)
    return found


def _manifest_character_entry(cast_root, character_id):
    """The manifest entry for one character, or None when the cast declares none for it."""
    data = _read_manifest(cast_root)
    if data is None:
        return None
    cid = _norm_id(character_id)
    for entry in data.get("characters") or []:
        if not isinstance(entry, dict):
            continue
        if _norm_id(entry.get("characterId")) == cid:
            return entry
    return None


def _anchor_policy(cast_root, character_id):
    """The crop policy a cast declares for one face, or None when it declares none.

    A cast that declares no anchor is not measured: an unmeasured face may be any crop its
    provider accepts.
    """
    entry = _manifest_character_entry(cast_root, character_id)
    if entry is None:
        return None
    declared = entry.get("anchor")
    if not isinstance(declared, dict):
        return None
    policy = dict(ANCHOR_POLICY)
    for key in ("maxAspectRatio", "minSide"):
        value = declared.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 1:
            raise PictureRefused(f"cast member {character_id} declares an unusable anchor {key}: {value!r}")
        policy[key] = int(value) if key == "minSide" else float(value)
    return policy


def check_face_anchor(cast_root, character_id, path, size):
    """Refuse a face that is not the crop its cast declared, so one pose cannot become every picture.

    Returns None when the cast declares no anchor or the face matches the declared crop.
    """
    policy = _anchor_policy(cast_root, character_id)
    if policy is None:
        return None
    if size is None:
        raise PictureRefused(f"cannot read the size of cast face {path}")
    width, height = size
    short, long = (width, height) if width <= height else (height, width)
    if not short:
        raise PictureRefused(f"cannot read the size of cast face {path}")
    if long / short > policy["maxAspectRatio"]:
        raise PictureRefused(
            f"cast face {path} is {width}x{height}; the anchor for {character_id} must be a face crop "
            f"(ratio at most {policy['maxAspectRatio']}:1), or every picture takes this pose")
    if short < policy["minSide"]:
        raise PictureRefused(
            f"cast face {path} is {width}x{height}; the anchor for {character_id} must be at least "
            f"{policy['minSide']} px on its short side")
    return None


def approved_in_scope_ids(cast_root):
    """In-scope character ids that have at least one numbered face file under cast_root."""
    if cast_root is None:
        return []
    root = Path(cast_root)
    if not root.is_dir():
        return []
    # A non-empty manifest is the roster; an empty/missing manifest discovers faces on disk
    # for in-scope ids only (tests and a fresh cast folder). A corrupt manifest is never treated
    # as empty: that would skip the roster while faces still served from disk.
    manifest_ids = _manifest_character_ids(root)
    approved = []
    for character_id in IN_SCOPE_IDS:
        if manifest_ids and character_id not in manifest_ids:
            continue
        if _list_face_files(root, character_id):
            approved.append(character_id)
    return approved


def face_file(cast_root, character_id):
    """Lowest-n approved face path for ``character_id``. Raises PictureRefused naming the character when missing."""
    cid = _norm_id(character_id)
    if not cid or cid not in IN_SCOPE:
        raise PictureRefused(f"character {character_id!r} is not an in-scope cast member for who")
    if cast_root is None:
        raise PictureRefused(f"missing face for {cid}: cast_root is not set")
    faces = _list_face_files(cast_root, cid)
    if not faces:
        raise PictureRefused(f"missing face for {cid}")
    return faces[0].resolve()


def advertised_who_enum(cast_root, self_id=None, him_id=None, *, pairs=False):
    """Live tool enum, or None when who must not be advertised.

    NULL cast_root or no in-scope approved face → None (capabilities omit who).
    ``none`` + ``me``/``him`` aliases + remaining bare ids; ``pairs=True`` (the live picture tool,
    GM 11/04) adds ``me_and_him`` when both faces are approved, one face per person.
    """
    approved = approved_in_scope_ids(cast_root)
    if not approved:
        return None
    self_id = _norm_id(self_id)
    him_id = _norm_id(him_id)
    values = ["none"]
    if self_id and self_id in approved:
        values.append("me")
    if him_id and him_id in approved:
        values.append("him")
    for character_id in approved:
        if character_id in (self_id, him_id):
            continue
        values.append(character_id)
    if pairs and self_id and him_id and self_id in approved and him_id in approved:
        values.append("me_and_him")
    return values


def canonical_who_from_set(character_ids, self_id=None, him_id=None):
    """Map a set of cast ids to a who token. Guests / unknown / empty → None.

    A single id that is not self/him stays the bare id (naming another cast
    member is ``who=<that id>``, never ``who=me``). Self+him is always ``me_and_him`` (not
    ``him_and_me``).
    """
    ids = {_norm_id(item) for item in (character_ids or ())}
    ids.discard(None)
    if not ids or not ids.issubset(IN_SCOPE):
        return None
    if len(ids) > 2:
        return None
    self_id = _norm_id(self_id)
    him_id = _norm_id(him_id)
    if len(ids) == 1:
        only = next(iter(ids))
        if self_id and only == self_id:
            return "me"
        if him_id and only == him_id:
            return "him"
        return only
    if self_id and him_id and ids == {self_id, him_id}:
        return "me_and_him"
    return None


def character_ids_for_who(who, self_id=None, him_id=None):
    """Ordered cast ids for a who token. Refuses unknown values by name."""
    if who is None or (isinstance(who, str) and not who.strip()):
        raise PictureRefused("who is required")
    if not isinstance(who, str):
        raise PictureRefused(f"unknown who value {who!r}")
    token = who.strip().lower()
    self_id = _norm_id(self_id)
    him_id = _norm_id(him_id)
    if token == "none":
        return []
    if token == "me":
        if not self_id:
            raise PictureRefused("who=me needs self_character_id")
        return [self_id]
    if token == "him":
        if not him_id:
            raise PictureRefused("who=him needs him_character_id")
        return [him_id]
    if token == "me_and_him":
        if not self_id or not him_id:
            raise PictureRefused("who=me_and_him needs self_character_id and him_character_id")
        return [self_id, him_id]
    if token in IN_SCOPE:
        return [token]
    raise PictureRefused(f"unknown who value {who!r}")


def face_legend(character_ids):
    """Sogni two-face prompt line: use face from picture N for {Name}."""
    if len(character_ids) < 2:
        return None
    parts = []
    for index, character_id in enumerate(character_ids, start=1):
        name = DISPLAY_NAMES.get(character_id, character_id)
        parts.append(f"picture {index} for {name}")
    return "use face from " + ", ".join(parts)


def who_extra_parameter(cast_root, self_id=None, him_id=None, *, pairs=False):
    """Hermes ``capabilities()['extra_parameters']`` snippet for who, or None when off."""
    enum = advertised_who_enum(cast_root, self_id, him_id, pairs=pairs)
    if not enum:
        return None
    return {
        "who": {
            "type": "string",
            "enum": list(enum),
            "description": (
                "Who appears in the picture: none (scenery, no face), me, him, "
                "me_and_him (both of you, each with your own face), "
                "or another cast member by id. Required when offered."
            ),
            "required": True,
        }
    }
