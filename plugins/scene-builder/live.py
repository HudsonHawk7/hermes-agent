"""Live quote/send path: engine from the recipe store, never from a profile config.

The pane and the Hermes tool call these functions. A caller engine is ignored.
Audio is a recipe field (never a silent default). Movement wording comes from
the active style, not from a line stored here.
"""
from __future__ import annotations

import copy

from .force_media_core import styles
from .errors import SceneBuilderError, refuse_secrets
from .quote import quote_scene
from .recipes import PINNED_ID, load_recipe, seed_pinned
from . import results as results_mod
from .send import send_scene

_AUDIO_OFF = frozenset({"off", "false", "none", "no", "0"})


def engine_from_store(store, recipe_id=None):
    """Pinned H3 mix when recipeId is omitted. Deep copy so the store stays put."""
    seed_pinned(store)
    rec_id = str(recipe_id or "").strip() or PINNED_ID
    rec = load_recipe(store, rec_id)
    engine = rec.get("engine")
    if not isinstance(engine, dict) or not engine:
        raise SceneBuilderError(400, "recipe has no engine", field="engine")
    return rec, copy.deepcopy(engine)


def _style_kind(kind):
    text = str(kind or "").strip()
    if text == "animate":
        return "video"
    return text or None


def _refuse_style(text, style, field, kind=None):
    if style is None:
        return
    word = styles.matched_refuse_word(text, style, kind=kind)
    if word:
        raise SceneBuilderError(
            400,
            f'refused: the active style {style.get("id")} forbids "{word}"',
            field=field,
        )


def apply_prompt_rules(body, require_complete=False, style=None):
    prompt = str(body.get("prompt") or "")
    kind = _style_kind(body.get("kind"))
    _refuse_style(prompt, style, "prompt", kind=kind)
    for field in ("place", "action", "camera", "wardrobe", "mood"):
        _refuse_style(str(body.get(field) or ""), style, field, kind=kind)
    if not require_complete:
        return
    on = audio_is_on(body.get("audio"))
    if on is None:
        raise SceneBuilderError(400, "audio is a recipe field, never a silent default", field="audio")
    if on and not prompt.strip():
        raise SceneBuilderError(400, "audio on requires a prompt", field="prompt")


def prepare(body, store, require_complete=False, config=None):
    """Fill engine from the recipe store. Caller engine is discarded. The active style is applied."""
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    refuse_secrets({k: v for k, v in body.items() if k not in {"engine"}})
    rec, engine = engine_from_store(store, body.get("recipeId"))
    filled = dict(body)
    filled.pop("op", None)
    filled["engine"] = engine
    if filled.get("audio") is None:
        if "audio" not in engine:
            raise SceneBuilderError(
                400, "audio is a recipe field, never a silent default", field="audio"
            )
        filled["audio"] = engine["audio"]
    style, record = styles.load_active(config or {})
    apply_prompt_rules(filled, require_complete=require_complete, style=style)
    if style is not None:
        text, _negative = styles.apply_style(
            filled.get("prompt") or "",
            style,
            {"supports_negative_prompt": False},
            kind=_style_kind(filled.get("kind")),
        )
        filled["prompt"] = text
        filled["style"] = {"id": style["id"], "version": style["version"]}
    else:
        filled["style"] = record
    return filled, rec


def audio_is_on(value):
    if value is None:
        return None
    if value is False or value == 0:
        return False
    text = str(value).strip().lower()
    if text in _AUDIO_OFF:
        return False
    return True


def quote(body, store, config=None):
    filled, rec = prepare(body, store, require_complete=False, config=config)
    quoted = quote_scene(filled, config=config)
    sent = results_mod.sent_recipe(filled, quoted)
    return {**quoted, "sent": sent, "recipeId": rec["id"]}


def send(body, store, results_root=None, config=None):
    filled, rec = prepare(body, store, require_complete=True, config=config)
    out = send_scene(filled, config=config)
    quoted = {"engine": out["engine"], "model": out["engine"].get("model")}
    sent = out.get("sent") or results_mod.sent_recipe(filled, quoted)
    sidecar = out.get("sidecar")
    if not sidecar:
        dest = str(filled.get("outputPath") or "").strip()
        if dest:
            sidecar = str(results_mod.write_sent_recipe(dest, sent)).replace("\\", "/")
        elif results_root is not None:
            sidecar = str(results_mod.write_sent_receipt(results_root, sent)).replace("\\", "/")
    return {**out, "sent": sent, "sidecar": sidecar, "recipeId": rec["id"]}
