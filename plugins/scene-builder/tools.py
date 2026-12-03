"""Hermes tool wrapping live quote/send. One tool, already on.

The recipe store and the results folder come from the profile's config.yaml
(`scene_builder.recipes_root`, `scene_builder.results_dir`); a missing key
is a named failure in the tool's answer, never a built-in folder.
"""
from __future__ import annotations

import json

from .errors import SceneBuilderError
from . import live
from .settings import Settings

TOOL_NAME = "scene_quote_send"
TOOLSET = "scene"
TOOL_DESCRIPTION = (
    "Quote Spark, send a scene card, or draft a style from notes. Engine comes "
    "from the pinned mix in the recipe store. Pass op=quote, op=send, or "
    "op=style_draft. style_draft writes a draft and returns a + / ~ / − diff. "
    "It cannot save a version. Do not pass engine."
)


def _schema(name, description, properties, required=()):
    return {
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": properties, "required": list(required)},
    }


SCHEMA = _schema(
    TOOL_NAME,
    TOOL_DESCRIPTION,
    {
        "op": {
            "type": "string",
            "enum": ["quote", "send", "style_draft"],
            "description": "quote, send, or style_draft. style_draft cannot save.",
        },
        "notes": {"type": "string", "description": "Style notes. Required for style_draft."},
        "name": {"type": "string", "description": "New style name. Omit to derive one from the notes."},
        "id": {"type": "string", "description": "Style id. Omit to derive one. Pass it to revise a draft."},
        "basedOn": {"type": "object", "description": "Saved style to copy. Omit = the active style."},
        "recipeId": {
            "type": "string",
            "description": "Recipe in the store. Omitted = the pinned H3 mix.",
        },
        "kind": {
            "type": "string",
            "enum": ["picture", "video", "animate"],
            "description": (
                "picture (a still), video (a clip), or animate (bring a picture to life). "
                "Required for send. A missing or unknown kind names these three."
            ),
        },
        "parts": {"type": "integer", "minimum": 1, "description": "Clip count."},
        "sendTo": {
            "type": "string",
            "description": "Profile the card is for. Chat omits this; the tool uses the running profile.",
        },
        "focusedProfile": {
            "type": "string",
            "description": (
                "Desktop pane only. Chat omits this; the tool fills the running profile. "
                "Must match sendTo when the pane sends it."
            ),
        },
        "who": {"type": "string", "description": "Who is in the scene."},
        "prompt": {"type": "string"},
        "negativePrompt": {"type": "string"},
        "seed": {"type": "integer"},
        "size": {"type": "string"},
        "fps": {"type": "integer"},
        "duration": {"type": "integer"},
        "audio": {
            "type": "string",
            "description": "From the recipe when omitted. Never a silent default.",
        },
        "place": {"type": "string"},
        "action": {"type": "string", "description": "What happens in the scene, not the tool op."},
        "camera": {"type": "string"},
        "wardrobe": {"type": "string"},
        "mood": {"type": "string"},
        "lookId": {"type": "string"},
        "outputPath": {
            "type": "string",
            "description": "When set, the exact recipe JSON is written beside this file.",
        },
    },
    required=("op",),
)


def already_on():
    """Slice 5: the tool is offered. Slice 6 is enable on a profile."""
    return True


def hermes_config():
    """The profile's config.yaml, read the way Hermes reads it."""
    from hermes_cli.config import load_config_readonly

    return load_config_readonly()


def running_profile():
    """The profile this tool is running in. Same order as hermes_cli.profiles.current_profile_name.

    Chat pins HERMES_PROFILE_NAME. A bound home override wins, the way a served profile does.
    hermes_constants is the install module both paths already use; hermes_cli is not on the
    plugin test path.
    """
    import os

    try:
        from hermes_constants import get_hermes_home, get_hermes_home_override, profile_name_for_home
    except ImportError as exc:
        raise SceneBuilderError(
            500,
            "cannot name the running profile: hermes_constants is not installed",
            field="focusedProfile",
        ) from exc
    if get_hermes_home_override() is None:
        for env_name in ("HERMES_PROFILE_NAME", "HERMES_PROFILE"):
            pinned = (os.environ.get(env_name) or "").strip()
            if pinned:
                return pinned
    name = (profile_name_for_home(get_hermes_home()) or "").strip()
    if not name:
        raise SceneBuilderError(
            500,
            "cannot name the running profile from HERMES_HOME",
            field="focusedProfile",
        )
    return name


def _fill_chat_profile(args):
    focused = str(args.get("focusedProfile") or "").strip()
    if focused:
        return args
    name = running_profile()
    filled = dict(args)
    filled["focusedProfile"] = name
    if not str(filled.get("sendTo") or "").strip():
        filled["sendTo"] = name
    return filled


def _payload(args, settings):
    if not isinstance(args, dict):
        raise SceneBuilderError(400, "body must be an object")
    op = str(args.get("op") or "").strip()
    if op == "quote":
        data = live.quote(args, settings.recipes_root, config=settings._cfg())
        spark = data.get("spark") or {}
        data["context"] = (
            f"{data.get('recipeId')} quote: {spark.get('perPart')} per part, "
            f"{spark.get('total')} total {spark.get('unit') or 'Spark'}"
        )
        return data
    if op == "send":
        data = live.send(args, settings.recipes_root, results_root=settings.results_dir, config=settings._cfg())
        data["context"] = f"Scene card ready for {data.get('card', {}).get('sendTo')}."
        return data
    if op == "style_draft":
        from .style_draft import create_or_revise
        return create_or_revise(settings._cfg(), args)
    raise SceneBuilderError(400, "op must be quote, send, or style_draft", field="op")


def handle(args, config_reader=None, **_kw):
    try:
        if isinstance(args, dict) and str(args.get("op") or "").strip() == "send":
            args = _fill_chat_profile(args)
        settings = Settings(config_reader or hermes_config)
        data = {"ok": True, **_payload(args, settings)}
    except SceneBuilderError as exc:
        data = {"ok": False, "error": str(exc), "status": exc.status}
        if exc.field:
            data["field"] = exc.field
    return json.dumps(data, ensure_ascii=False)
