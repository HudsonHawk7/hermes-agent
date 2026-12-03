"""Who: the cast roster with each member's lowest-n approved face under ``image_gen.sogni.cast_root``.

A missing face is named (``face: null``), never invented. A NULL cast_root is a named reason on the
answer, not an error, so the pane can still show names and the Someone-new box.
"""
from __future__ import annotations

from .errors import SceneBuilderError
from .force_media_core import cast_who
from .force_media_core.cast_roster import DISPLAY_NAMES, IN_SCOPE_IDS
from .force_media_core.errors import PictureRefused

PREFIX = "image_gen.sogni"


def _sogni_section(cfg):
    section = cfg.get("image_gen") if isinstance(cfg, dict) else None
    inner = section.get("sogni") if isinstance(section, dict) else None
    return inner if isinstance(inner, dict) else {}


def _text_or_none(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def cast_root_of(cfg):
    return _text_or_none(_sogni_section(cfg).get("cast_root"))


def members(cfg):
    """``{"castRoot", "reason", "selfId", "himId", "cast": [{"id", "name", "face"}]}``."""
    section = _sogni_section(cfg)
    root = cast_root_of(cfg)
    reason = None if root else f"{PREFIX}.cast_root is not set in this profile's config.yaml"
    cast = []
    for cid in IN_SCOPE_IDS:
        face = None
        if root:
            try:
                face = cast_who.face_file(root, cid).name
            except PictureRefused:
                face = None
        cast.append({"id": cid, "name": DISPLAY_NAMES.get(cid, cid), "face": face})
    return {
        "castRoot": root,
        "reason": reason,
        "selfId": _text_or_none(section.get("self_character_id")),
        "himId": _text_or_none(section.get("him_character_id")),
        "cast": cast,
    }


def face_bytes(cfg, character_id):
    """``(bytes, media_type)`` for the face file. The pane runs from a ``file://`` document, so an ``<img src>``
    can never reach the gateway; the bytes travel through the same REST door as every other call."""
    from .force_media_core.local_pictures import IMAGE_TYPES

    path = face_path(cfg, character_id)
    media = IMAGE_TYPES.get(path.suffix.lower())
    if media is None:
        raise SceneBuilderError(404, f"missing face for {character_id}: {path.name} is not a picture", field="who")
    return path.read_bytes(), media


def face_path(cfg, character_id):
    """The absolute face file for ``character_id``, or a named refusal.

    A missing ``cast_root`` is a 503 on the setting. A set root with no file for this person is a 404
    naming them. Quote turns either into a named hold before the CLI runs; the face route returns the
    status as-is."""
    root = cast_root_of(cfg)
    if root is None:
        raise SceneBuilderError(503, f"{PREFIX}.cast_root is not set in this profile's config.yaml",
                                field=f"{PREFIX}.cast_root")
    try:
        return cast_who.face_file(root, character_id)
    except PictureRefused as exc:
        raise SceneBuilderError(404, str(exc), field="who") from None
