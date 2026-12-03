"""Exact recipe as sent to Sogni: one writer, one list.

The writer and the list live in `force_media_core.sent_recipe` so the Sogni
video path and the scene builder put the same JSON beside every output.
This module only maps the request body to that writer and turns its
failures into named HTTP errors. There is no default results folder:
`scene_builder.results_dir` names it (see `settings.py`).
"""
from __future__ import annotations

from .errors import SceneBuilderError, refuse_secrets
from .force_media_core import sent_recipe as core

SCHEMA = core.SCHEMA
MEDIA_SUFFIXES = core.MEDIA_SUFFIXES
SENT_FIELDS = core.SENT_FIELDS
sidecar_path = core.sidecar_path
list_results = core.list_results


def _first(body, engine, *names):
    for src in (body, engine):
        if not isinstance(src, dict):
            continue
        for name in names:
            if name in src and src[name] is not None:
                return src[name]
    return None


def sent_recipe(body, quoted=None):
    """Copy the recipe as sent. Missing fields stay None. LoRA order is preserved."""
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    if not isinstance(quoted, dict):
        quoted = {}
    engine = quoted.get("engine")
    if not isinstance(engine, dict):
        raw = body.get("engine")
        engine = raw if isinstance(raw, dict) else {}
    loras_src = engine.get("loras") or []
    try:
        sent = core.sent_recipe(
            model=quoted.get("model") or engine.get("model") or None,
            loras=loras_src,
            prompt=_first(body, engine, "prompt"),
            negative_prompt=_first(body, engine, "negativePrompt", "negative_prompt"),
            seed=_first(body, engine, "seed"),
            size=_first(body, engine, "size"),
            fps=_first(body, engine, "fps"),
            duration=_first(body, engine, "duration", "seconds", "clipSeconds"),
            audio=_first(body, engine, "audio"),
            style=_first(body, engine, "style"),
        )
    except core.SentRecipeError as exc:
        raise SceneBuilderError(400, str(exc), field=exc.field) from None
    refuse_secrets(sent)
    return sent


def write_sent_recipe(output_path, sent):
    """The one writer (core). Dest is the output file or the sidecar path itself."""
    if not isinstance(sent, dict):
        raise SceneBuilderError(400, "sent recipe must be an object")
    refuse_secrets(sent)
    try:
        return core.write_sent_recipe(output_path, sent)
    except core.SentRecipeError as exc:
        raise SceneBuilderError(400, str(exc), field=exc.field) from None


def write_sent_receipt(root, sent, when=None):
    if not isinstance(sent, dict):
        raise SceneBuilderError(400, "sent recipe must be an object")
    refuse_secrets(sent)
    try:
        return core.write_sent_receipt(root, sent, when=when)
    except core.SentRecipeError as exc:
        raise SceneBuilderError(400, str(exc), field=exc.field) from None
