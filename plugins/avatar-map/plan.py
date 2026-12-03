"""force.segment-plan.v1: the one page per scene set that says exactly which clips a build run asks for
(video-map DESIGN §6 step 2, §7 layout note "plan.json ← what was asked for").

The editor (S4) writes one when the GM clicks "Make this set"; the build CLI reads it and asks for nothing
else. A plan carries the set's name and privacy, the pose anchors (one is enough: DESIGN §6.5's working set
is a base loop, a spark, a closer and a bridge from a single still), and one segment row per clip: id, name,
kind, in/out anchors, the banked prompt wording, and the generated seconds.

Every kind is first+last frame (the GM's H3 mix). A clip lands at the seconds it asked for, inside
2–15 s — there is no reverse loop. 15 seconds is written as the H3 snap, 15.08 s / 362 frames. ``enter`` and ``exit`` are the later two-pose clips (§2 phase note)
and a v1 plan refuses them by name.
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import prompts
from . import review
from .commands import stamp_tags
from .durations import duration_key, seconds_for
from .force_media_core import video_loras

PLAN_SCHEMA = "force.segment-plan.v1"

MIRRORED = ("base", "spark")      # rest and spark; both ends are stills now, not a reverse loop
FORWARD = ("closer", "bridge")    # these render straight, verified against the out anchor
PHASE_TWO = ("enter", "exit")     # later two-pose kinds: named in refusals so a plan says why
KINDS = MIRRORED + FORWARD + PHASE_TWO

MIN_S, MAX_S = 2, 15              # the manifest's durationMs bounds are 2000–15100


_PLAIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class PlanError(RuntimeError):
    pass


def plain_name(name, what):
    """The same folder-name rule the manifest loader enforces; ids travel as folders under the set."""
    if not isinstance(name, str) or not _PLAIN.match(name) or name in (".", ".."):
        raise PlanError(f"{what} {name!r} is not a plain folder name")
    return name


@dataclass
class PlanAnchor:
    id: str
    name: str
    still: str                    # the pose still's path relative to the set folder (e.g. "anchors/A0.png")


@dataclass
class PlannedSegment:
    id: str
    name: str
    kind: str
    anchor_in: str
    anchor_out: str
    prompt: str
    duration_s: int               # seconds asked of the provider; the clip lands at this length (no boomerang)
    tags: dict = field(default_factory=dict)
    target_set: str | None = None  # a bridge only: the other set whose anchorOut still is the last frame


@dataclass
class SegmentPlan:
    set_id: str
    name: str
    private: bool
    anchors: dict                 # anchor id -> PlanAnchor
    primary_anchor_id: str
    segments: list                # PlannedSegment, in plan order — the manifest keeps the same order
    size: tuple | None = None     # optional [width, height]; absent means the set uses avatar_map.size
    persona: dict | None = None   # idle clips read her look from this record; absent means no idle clip

    def anchor(self, anchor_id):
        return self.anchors[anchor_id]


def _words(text, owner):
    if not isinstance(text, str) or not text.strip():
        raise PlanError(f"{owner}: name must be words")
    return text.strip()


def _still_path(text, owner):
    if not isinstance(text, str) or not text.strip():
        raise PlanError(f"{owner}: still must be the pose still's path relative to the set folder")
    if text.startswith(("/", "\\")) or ".." in Path(text).parts or ":" in text:
        raise PlanError(f"{owner}: still {text!r} must stay inside the set folder (a relative path)")
    return text


def _segment(data, anchors):
    owner = f"segment {data.get('id', '?')}"
    kind = data.get("kind")
    if kind in PHASE_TWO:
        raise PlanError(f"{owner}: kind {kind!r} is phase 2 — those are the later two-pose clips "
                        f"(video-map DESIGN §2); one still builds base, spark, closer and bridge")
    if kind not in KINDS:
        raise PlanError(f"{owner}: kind {kind!r} is not one of {', '.join(KINDS)}")
    duration = data.get("durationS")
    if type(duration) is not int or duration < MIN_S or duration > MAX_S:
        raise PlanError(f"{owner}: durationS must be a whole {MIN_S}–{MAX_S} seconds")
    anchor_in = data.get("anchorIn")
    anchor_out = data.get("anchorOut")
    target_set = data.get("targetSet")
    if target_set is not None:
        if kind != "bridge":
            raise PlanError(f"{owner}: targetSet is only for a bridge (take off X lands in the other set)")
        target_set = plain_name(target_set, f"{owner} targetSet")
        if anchor_in not in anchors:
            raise PlanError(f"{owner}: anchorIn {anchor_in!r} is not one of the plan's anchors "
                            f"({', '.join(anchors)})")
    else:
        for label, anchor_id in (("anchorIn", anchor_in), ("anchorOut", anchor_out)):
            if anchor_id not in anchors:
                raise PlanError(f"{owner}: {label} {anchor_id!r} is not one of the plan's anchors "
                                f"({', '.join(anchors)})")
    prompt = data.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise PlanError(f"{owner}: prompt must be the banked wording (avatar_map.prompts), never empty")
    tags = data.get("tags", {})
    if not isinstance(tags, dict):
        raise PlanError(f"{owner}: tags must be a map when present")
    segment_id = plain_name(data.get("id"), f"{owner} id")
    name = _words(data.get("name"), owner)
    return PlannedSegment(segment_id, name, kind, anchor_in, anchor_out, prompt.strip(), duration,
                          stamp_tags(dict(tags), segment_id, name), target_set)


def _validate(plan):
    plain_name(plan.set_id, "the scene set id")
    _words(plan.name, "plan")
    if not isinstance(plan.private, bool):
        raise PlanError("plan: private must be true or false")
    if not plan.anchors:
        raise PlanError("plan: at least one pose anchor (one still is enough for the working set)")
    for anchor in plan.anchors.values():
        plain_name(anchor.id, "anchor id")
        _words(anchor.name, f"anchor {anchor.id}")
        _still_path(anchor.still, f"anchor {anchor.id}")
    if plan.primary_anchor_id not in plan.anchors:
        raise PlanError(f"plan: primaryAnchor {plan.primary_anchor_id!r} is not one of the plan's anchors")
    if not plan.segments:
        raise PlanError("plan: no segments — the page the GM saw listed the clips it asks for")
    seen = set()
    for segment in plan.segments:
        if segment.id in seen:
            raise PlanError(f"plan: segment id {segment.id!r} twice")
        seen.add(segment.id)
    return plan


def _positive_pair(raw):
    if isinstance(raw, list) and len(raw) == 2 and all(type(n) is int and n > 0 for n in raw):
        return (raw[0], raw[1])
    return None


def configured_video_sizes(cfg):
    """The video model's allowed frames, named: video_gen.sogni.sizes.* ."""
    section = cfg.get("video_gen") if isinstance(cfg, dict) else None
    sogni_cfg = section.get("sogni") if isinstance(section, dict) else None
    sizes = sogni_cfg.get("sizes") if isinstance(sogni_cfg, dict) else None
    if not isinstance(sizes, dict) or not sizes:
        raise PlanError("video_gen.sogni.sizes is not set — a plan size must be one of those")
    found = []
    for name, pair in sizes.items():
        parsed = _positive_pair(pair)
        if parsed is not None:
            found.append((str(name), parsed))
    if not found:
        raise PlanError("video_gen.sogni.sizes has no [width, height] — a plan size must be one of those")
    return found


def _checked_size(raw, cfg):
    """A present size is refused before it is kept: bad shape first, then a frame the model does not have."""
    parsed = _positive_pair(raw)
    if parsed is None:
        raise PlanError("plan: size must be [width, height] of two positive whole numbers, or left out")
    if cfg is None:
        raise PlanError(
            f"plan: size {parsed[0]}x{parsed[1]} is set but video_gen.sogni.sizes was not given to check it")
    allowed = configured_video_sizes(cfg)
    for _name, pair in allowed:
        if pair == parsed:
            return parsed
    listed = ", ".join(f"{name} {width}x{height}" for name, (width, height) in allowed)
    raise PlanError(
        f"plan: size {parsed[0]}x{parsed[1]} is not one of video_gen.sogni.sizes ({listed})")


def load_plan(path, cfg=None):
    """Read and validate one force.segment-plan.v1 file; anything else is a PlanError that says where.

    Optional ``size`` must be two positive ints and one of ``video_gen.sogni.sizes`` (pass ``cfg``).
    Left out, the set keeps avatar_map.size.
    """
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise PlanError(f"{path}: not a force.segment-plan.v1 file — nothing readable there")
    except ValueError:
        raise PlanError(f"{path}: not a force.segment-plan.v1 file — the JSON does not parse")
    if not isinstance(data, dict) or data.get("schema") != PLAN_SCHEMA:
        raise PlanError(f"{path}: schema is not 'force.segment-plan.v1'")
    raw_anchors = data.get("anchors") or {}
    if not isinstance(raw_anchors, dict) or any(not isinstance(row, dict) for row in raw_anchors.values()):
        raise PlanError(f"{path}: anchors must be a map of anchor id -> {{name, still}}")
    raw_segments = data.get("segments") or []
    if not isinstance(raw_segments, list) or any(not isinstance(row, dict) for row in raw_segments):
        raise PlanError(f"{path}: segments must be a list of clip rows")
    anchors = {aid: PlanAnchor(aid, _words(row.get("name"), f"anchor {aid}"),
                               _still_path(row.get("still"), f"anchor {aid}"))
               for aid, row in raw_anchors.items()}
    segments = [_segment(_with_kind_duration(row, cfg), anchors) for row in raw_segments]
    size = _checked_size(data["size"], cfg) if "size" in data else None
    return _validate(SegmentPlan(data.get("setId"), _words(data.get("name"), "plan"),
                                 data.get("private"), anchors, data.get("primaryAnchor"), segments, size,
                                 _persona(data.get("persona"))))


def _persona(raw):
    """A persona record is data. Absent is fine; a present record must name an id and a look."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise PlanError("persona must be an object")
    persona_id = raw.get("id")
    description = raw.get("description")
    if not isinstance(persona_id, str) or not persona_id.strip():
        raise PlanError("persona.id is missing")
    if not isinstance(description, str) or not description.strip():
        raise PlanError("persona.description is missing — her look is read from the record, not from source")
    return {"id": persona_id.strip(), "description": description.strip()}


def _segment_row(segment):
    """One segment as JSON, with the H3 snapped length written beside the asked seconds."""
    frames, label = video_loras.snap_h3(segment.duration_s)
    row = {"id": segment.id, "name": segment.name, "kind": segment.kind, "anchorIn": segment.anchor_in,
           "anchorOut": segment.anchor_out, "prompt": segment.prompt, "durationS": segment.duration_s,
           "snappedS": label, "frames": frames}
    tags = stamp_tags(segment.tags, segment.id, segment.name)
    if tags:
        row["tags"] = tags
    if segment.target_set:
        row["targetSet"] = segment.target_set
    return row


def plan_to_dict(plan):
    """The v1 page as JSON-ready data (what S4 writes after the click, what the build archives)."""
    data = {"schema": PLAN_SCHEMA, "setId": plan.set_id, "name": plan.name, "private": plan.private,
            "anchors": {aid: {"name": anchor.name, "still": anchor.still}
                        for aid, anchor in plan.anchors.items()},
            "primaryAnchor": plan.primary_anchor_id,
            "segments": [_segment_row(segment) for segment in plan.segments]}
    if plan.size is not None:
        data["size"] = [plan.size[0], plan.size[1]]
    if plan.persona is not None:
        data["persona"] = {"id": plan.persona["id"], "description": plan.persona["description"]}
    return data


def write_plan(plan, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan_to_dict(_validate(plan)), indent=2) + "\n", encoding="utf-8")
    return path


def _with_kind_duration(row, cfg):
    """A row with no durationS gets the kind's setting. An own durationS is left alone."""
    if row.get("durationS") is not None:
        return row
    words = " ".join(part for part in (row.get("name"), row.get("prompt")) if isinstance(part, str))
    segment_id = str(row.get("id") or "")
    if duration_key(row.get("kind"), segment_id, words) is None:
        return row
    filled = dict(row)
    filled["durationS"] = seconds_for(cfg, row.get("kind"), segment_id=segment_id, words=words)
    return filled


def draft(set_id, name, anchor_id, anchor_name, still, variations=None, feel=None, cfg=None):
    """The smallest honest plan: one segment per kind from the prompt bank (DESIGN §6.5's working set).
    Lengths come from avatar_map.durations. A missing key is named. There is no code default.
    ``variations`` maps a kind to a banked variation name when the default is not wanted.
    ``feel`` maps a non-base kind to emotion, energy, camera and keywords. A non-base clip with no feel
    is refused — a tagless clip cannot be chosen on a call."""
    variations = variations or {}
    feel = feel or {}
    anchor = PlanAnchor(anchor_id, anchor_name, still)
    picked = []
    for kind in prompts.kinds():
        chosen = variations.get(kind) or prompts.entries(kind)[0]["variation"]
        entry = next(row for row in prompts.entries(kind) if row["variation"] == chosen)
        segment_id = f"{kind}-{chosen}-01"
        if kind != "base":
            gap = review.feel_gap(feel.get(kind))
            if gap:
                raise PlanError(
                    f"{segment_id}: {gap} — a non-base clip needs emotion, energy and keywords")
        picked.append((kind, chosen, entry, segment_id))
    segments = []
    for kind, chosen, entry, segment_id in picked:
        duration = seconds_for(cfg, kind, segment_id=segment_id, words=entry["prompt"])
        segment = PlannedSegment(segment_id, chosen.replace("-", " ").title(), kind,
                                 anchor_id, anchor_id, entry["prompt"], duration)
        if kind != "base":
            segment.tags = review.checked_tags(feel[kind])
        segments.append(segment)
    return _validate(SegmentPlan(set_id, name, False, {anchor_id: anchor}, anchor_id, segments))
