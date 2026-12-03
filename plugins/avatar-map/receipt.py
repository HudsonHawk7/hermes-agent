"""Persona id and anchor hash on the recipe beside each landed clip.

The sent sidecar already records model, LoRAs, prompt, size and duration.
This stamps the persona record id and the anchor still's sha256 onto that
same file, so the sheet can show whose look was used without a name in source.
"""
import hashlib
from pathlib import Path

from .force_media_core import sent_recipe


def anchor_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stamp(clip_path, persona_id, anchor_sha, source_sidecar=None):
    """Write personaId and anchorSha256 onto the clip's sent sidecar. Missing sidecar gets a named one."""
    if not isinstance(persona_id, str) or not persona_id.strip():
        raise sent_recipe.SentRecipeError("personaId is missing")
    if not isinstance(anchor_sha, str) or len(anchor_sha) != 64:
        raise sent_recipe.SentRecipeError("anchorSha256 must be the anchor still's sha256")
    data = None
    if source_sidecar:
        data = sent_recipe.read_sent_recipe(source_sidecar)
    if data is None:
        data = sent_recipe.read_sent_recipe(sent_recipe.sidecar_path(clip_path))
    if data is None:
        data = {"schema": sent_recipe.SCHEMA}
        for field in sent_recipe.SENT_FIELDS:
            data[field] = None
    data["personaId"] = persona_id.strip()
    data["anchorSha256"] = anchor_sha
    return sent_recipe.write_sent_recipe(clip_path, data)
