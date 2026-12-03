"""Her moves tools as Hermes sees them: the schemas (pinned by tests/avatar_map_tool_schemas.json), the
handlers that turn a service answer into the JSON text a tool returns, and the check that withdraws all of them
while avatar_map.library_dir is not set. make_move queues a new move; it does not render."""
import json

from .force_media_core.settings import SettingsError
from .manifest import library_dir

TOOLSET = "avatar"

_SEGMENTS = {"type": "array", "items": {"type": "string"},
             "description": "Clip ids in the order to play them (from moves_library)."}
_SCENE_SET = {"type": "string", "description": "The set to use; the set the call is on when left out."}


def _schema(name, description, properties, required=()):
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required)}}


SCHEMAS = {
    "plan_moves": _schema(
        "plan_moves",
        "Plan a route of your own short clips for this reply, from the pose you are on now: explicit clip ids, "
        "or an intent (kind, emotion, energy, keywords, count) resolved to clips. Nothing plays yet; the answer "
        "names the route, what was skipped and why, and a routeId for play_moves.",
        {"segments": _SEGMENTS,
         "intent": {"type": "object", "description": "What you mean, when you do not name clips.",
                    "properties": {"kind": {"type": "string", "enum": ["spark", "closer", "bridge"]},
                                   "emotion": {"type": "string"}, "energy": {"type": "string"},
                                   "keywords": {"type": "array", "items": {"type": "string"}},
                                   "count": {"type": "integer", "minimum": 1}}},
         "sceneSet": _SCENE_SET,
         "note": {"type": "string", "description": "Why, in a few words (shown nowhere; kept with the plan)."}}),
    "play_moves": _schema(
        "play_moves",
        "Queue a planned route (routeId) or clip ids on the call screen. It starts after the current clip ends, "
        "on the shared pose, so the join is invisible; when 'now' it still waits for the current clip. Returns "
        "only what the call screen confirmed.",
        {"routeId": {"type": "string", "description": "A routeId from plan_moves."},
         "segments": _SEGMENTS,
         "when": {"type": "string", "enum": ["after_current", "now"],
                  "description": "after_current (default) or now; both wait for the current clip to end."},
         "sceneSet": _SCENE_SET}),
    "back_to_rest": _schema(
        "back_to_rest",
        "Drop whatever is queued and return to your resting loop after the current clip ends.",
        {"reason": {"type": "string", "description": "Why, in a few words."}, "sceneSet": _SCENE_SET}),
    "moves_status": _schema(
        "moves_status",
        "What the call screen reported last: whether it is open, what is playing, what is queued, the pose you "
        "are on, the last error, and how many clips and sets are ready.",
        {}),
    "moves_library": _schema(
        "moves_library",
        "The clips you may use, with their kind, poses, length, tags and whether the file carries sound, so you "
        "can plan by feeling. Private sets are listed only when avatar_map.private_sets is on.",
        {"sceneSet": _SCENE_SET}),
    "switch_scene": _schema(
        "switch_scene",
        "Walk to another set through a bridge clip from the pose you are on. Refused, with the reason, when no "
        "bridge exists; bridges are made off the call.",
        {"sceneSet": {"type": "string", "description": "The set to walk to."}}, required=("sceneSet",)),
    "make_move": _schema(
        "make_move",
        "Queue a new move the library does not have, from the pose she is on. Appends one pending row to the "
        "active desk-call job plan so the scheduled job renders it later. Does not render during her turn. "
        "If a ready clip already matches his exact words for this pose and outfit, returns that clip and does "
        "not queue. She says okay, hold on a sec only when a row was queued.",
        {"words": {"type": "string", "description": "What he said, in his words."},
         "fromPose": {"type": "string",
                      "description": "The pose she is on. Omit only when the call screen has reported it."},
         "sceneSet": _SCENE_SET},
        required=("words",)),
}


def tools_available(config):
    """True only when avatar_map.library_dir is set to a full path; Hermes calls this before offering the tools."""
    try:
        library_dir(config or {})
    except SettingsError:
        return False
    return True


def handlers(service):
    """Hermes calls ``handler(args, **kw)`` and shows the returned text to her; every answer is JSON with ``ok``
    and ``context``."""
    def text(call):
        def handler(args, **_kw):
            return json.dumps(call(args), ensure_ascii=False)
        return handler
    return {"plan_moves": text(service.plan), "play_moves": text(service.play),
            "back_to_rest": text(service.back_to_rest), "moves_status": text(service.status),
            "moves_library": text(service.library), "switch_scene": text(service.switch_scene),
            "make_move": text(service.make_move)}
