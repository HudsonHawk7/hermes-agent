"""A route is the clips she will play, in order. It is checked from the pose she is on right now with the set's
own join rule (``manifest.edges``): each clip must start where the one before it ended, be ready, and not sit on
the set's never list; what fails is named with its reason and skipped, never dropped silently; and the route
always ends on a rest clip, added if she forgot, which obeys the never list too."""
import json
import os

from .manifest import edges
from .manifest import visible_sets

ROUTES_SCHEMA = "force.avatar-map.routes.v1"


class RouteRefused(RuntimeError):
    pass


def _pose(scene, anchor_id):
    return f"the {scene.anchors[anchor_id].name} pose"


def label(scene, clip_id):
    """A clip's name for a sentence (AC 18: no engine id in a card's words); an id the set does not know is
    quoted as it was given, since the name is what is unknown."""
    segment = scene.segments.get(clip_id) if isinstance(clip_id, str) else None
    return segment.name if segment else f'"{clip_id}"'


def rejected_sentence(scene, rejected):
    return ", ".join(f"{label(scene, item['id'])} ({item['reason']})" for item in rejected)


def _way_home(scene, current, previous, allowed):
    """The ready clip that starts where she is and ends on the home pose, the same pick as a rest clip:
    heaviest, then first by id. None when she is already home or no such clip may follow."""
    home = scene.primary_anchor
    if current == home:
        return None
    options = [segment for segment in scene.segments.values()
               if segment.state == "ready" and segment.kind != "base" and segment.id != previous
               and segment.anchor_in == current and segment.anchor_out == home
               and (previous is None or (previous, segment.id) in allowed)]
    if not options:
        return None
    return min(options, key=lambda segment: (-scene.weights.get(segment.id, 1), segment.id))


def _rest_clip(scene, anchor_id, previous, allowed):
    """The rest clip that may follow ``previous`` and starts on ``anchor_id``: the heaviest by manifest weight,
    then the first by id. ``None`` when every candidate is missing, set aside or on the never list."""
    rests = [segment for segment in scene.segments.values()
             if segment.kind == "base" and segment.state == "ready" and segment.anchor_in == anchor_id
             and (previous is None or (previous, segment.id) in allowed)]
    if not rests:
        return None
    return min(rests, key=lambda segment: (-scene.weights.get(segment.id, 1), segment.id))


def _refused(rejected, error):
    return {"ok": False, "route": [], "appendedBase": False, "rejected": rejected, "totalMs": 0, "error": error}


def validate(scene, segment_ids, from_anchor):
    """Checks ``segment_ids`` from ``from_anchor``. Returns ``{ok, route, appendedBase, rejected, totalMs}`` and,
    when nothing can play, ``error`` in plain words."""
    if from_anchor not in scene.anchors:
        return _refused([], f"the reported pose is not one of the poses of {scene.name}")
    if not segment_ids:
        return _refused([], "no clips were given")
    allowed = set(edges(scene))
    route, rejected, current, previous = [], [], from_anchor, None
    for segment_id in segment_ids:
        segment = scene.segments.get(segment_id) if isinstance(segment_id, str) else None
        if not isinstance(segment_id, str):
            reason = "not a clip id"
        elif segment is None:
            reason = "unknown clip"
        elif segment.state == "missing":
            reason = "file missing"
        elif segment.state == "pending":
            reason = "waiting for the GM (pending)"
        elif segment.state == "rejected":
            score = "unscored" if segment.anchor_match is None else f"{segment.anchor_match:.2f}"
            reason = f"set aside at build (anchor match {score})"
        elif segment.anchor_in != current:
            reason = f"does not start on {_pose(scene, current)}"
        elif previous is not None and (previous, segment_id) not in allowed:
            reason = f"{label(scene, previous)} → {label(scene, segment_id)} is on the never list"
        else:
            route.append(segment_id)
            current, previous = segment.anchor_out, segment_id
            continue
        rejected.append({"id": str(segment_id), "reason": reason})
    if not route:
        return _refused(rejected, f"nothing valid remains: {rejected_sentence(scene, rejected)}")
    appended = False
    last = scene.segments[route[-1]]
    # A closer that ends off home gets the clip that brings her home, the same way a base is appended.
    if current != scene.primary_anchor:
        way = _way_home(scene, current, previous, allowed)
        if way is not None:
            route.append(way.id)
            current, previous, last = way.anchor_out, way.id, way
    # A closer that starts and ends on the same pose is already home. It does not need a rest clip after it.
    if last.kind == "closer" and last.anchor_in == last.anchor_out:
        appended = False
    elif last.kind != "base":
        rest = _rest_clip(scene, current, previous, allowed)
        if rest is None:
            return _refused(rejected, f"no rest clip starts on {_pose(scene, current)}; add a move back to "
                                      f"{scene.anchors[scene.primary_anchor].name}")
        route.append(rest.id)
        appended = True
    total = sum(scene.segments[segment_id].duration_ms for segment_id in route)
    return {"ok": True, "route": route, "appendedBase": appended, "rejected": rejected, "totalMs": total}


def visible_scene(library, set_id, show_private):
    """A private set she may not see gets the very same answer as a set that does not exist, so the refusal
    never tells her the set is there."""
    scene = library.sets.get(set_id)
    if scene is None or (scene.private and not show_private):
        raise RouteRefused(f"no set named {set_id} in the {library.skin} library")
    return scene


def _routes_path(scene):
    return scene.dir / "routes.json"


def load_routes(scene):
    """The named routes saved beside the manifest; none saved means none, which is not an error."""
    path = _routes_path(scene)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise RouteRefused(f"routes.json is not valid JSON: {path} ({exc})") from None
    if not isinstance(data, dict):
        raise RouteRefused(f"routes.json must be a JSON object: {path}")
    if data.get("schema") != ROUTES_SCHEMA or not isinstance(data.get("routes"), dict):
        raise RouteRefused(f"routes.json is not a {ROUTES_SCHEMA} file: {path}")
    return data["routes"]


def save_routes(scene, named_routes):
    """Every route is checked from the set's primary pose before anything is written, so routes.json never holds
    a route the call would refuse; it must already end on a rest clip (nothing is added on save). The file is
    written whole beside the old one and swapped in, so a failed write leaves the old routes as they were."""
    for name, segment_ids in named_routes.items():
        if not isinstance(name, str) or not name.strip():
            raise RouteRefused("a route needs a name")
        result = validate(scene, list(segment_ids), scene.primary_anchor)
        if not result["ok"]:
            raise RouteRefused(f'route "{name}": {result["error"]}')
        if result["rejected"]:
            raise RouteRefused(f'route "{name}": {rejected_sentence(scene, result["rejected"])}')
        if result["appendedBase"]:
            raise RouteRefused(f'route "{name}": it must end on a rest clip')
    payload = {"schema": ROUTES_SCHEMA, "routes": {name: list(ids) for name, ids in named_routes.items()}}
    path = _routes_path(scene)
    staging = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    staging.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        os.replace(staging, path)
    finally:
        if staging.exists():
            staging.unlink()


__all__ = ["ROUTES_SCHEMA", "RouteRefused", "load_routes", "save_routes", "validate", "visible_scene",
           "visible_sets"]
