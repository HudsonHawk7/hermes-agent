"""Desk-call command words, and the queue a new move rides on.

Spoken words resolve to a ready clip only when that clip is valid for the pose
and outfit she is on right now. A miss is not a guess: make_move appends one
pending row to the active desk-call job plan and stops. The scheduled job
renders it later. This module never starts a render.
"""
import json
import re
from pathlib import Path

from .recipe import apply_prompt
from .recipe import line as recipe_line
from .routes import RouteRefused
from .durations import seconds_for

# The phrase he says, then the id or name fragments that mean that move.
# A fragment is matched as a whole word, so "stand" does not claim "understand".
BANKED = (
    ("lean in", ("lean in",)),
    ("stand up", ("stand up",)),
    ("turn around", ("turn around",)),
    ("sit back down", ("sit back down", "sit down")),
    ("take off your blazer", ("take off your blazer", "take off blazer", "blazer")),
    ("do a sexy pose", ("do a sexy pose", "sexy pose")),
)

HOLD_ON = "okay, hold on a sec"


def _blob(segment_id, name):
    text = f" {segment_id or ''} {name or ''} ".casefold()
    return re.sub(r"[\s_\-]+", " ", text)


def keywords_for(segment_id, name):
    """The banked phrases this clip's id or name already names. Empty when it names none."""
    blob = _blob(segment_id, name)
    found = []
    for phrase, aliases in BANKED:
        if any(f" {alias} " in blob for alias in aliases):
            found.append(phrase)
    return found


def stamp_tags(tags, segment_id, name):
    """Add a banked phrase the id or name already names. A phrase already listed is not duplicated."""
    if not isinstance(tags, dict):
        raise RouteRefused("tags must be a map")
    stamped = dict(tags)
    current = [item for item in (stamped.get("keywords") or []) if isinstance(item, str)]
    have = {item.casefold() for item in current}
    extra = [phrase for phrase in keywords_for(segment_id, name) if phrase.casefold() not in have]
    if extra:
        stamped["keywords"] = current + extra
    return stamped


def outfit_ok(tags, outfit):
    """A tagged clip plays only in that outfit. An untagged clip plays only when the call has named none."""
    tagged = tags.get("outfit") if isinstance(tags, dict) else None
    tagged = tagged.strip() if isinstance(tagged, str) and tagged.strip() else None
    if not outfit:
        return tagged is None
    return tagged is not None and tagged.casefold() == outfit.casefold()


def keyword_hit(wanted, have):
    """True when no keywords were asked, or one asked phrase is one of the clip's phrases."""
    if not wanted:
        return True
    phrases = {str(item).casefold().strip() for item in have if isinstance(item, str) and item.strip()}
    return any(str(word).casefold().strip() in phrases for word in wanted)


def match_clip(segments, words, pose, outfit):
    """A ready clip whose name or keyword is his exact words, on this pose and outfit. None when there is not one."""
    spoken = words.casefold().strip()
    hits = []
    for segment in segments:
        if segment.state != "ready" or segment.anchor_in != pose or segment.kind == "base":
            continue
        if not outfit_ok(segment.tags, outfit):
            continue
        names = {segment.name.casefold().strip()}
        names.update(
            str(item).casefold().strip()
            for item in (segment.tags.get("keywords") or [])
            if isinstance(item, str) and item.strip()
        )
        if spoken in names:
            hits.append(segment)
    if not hits:
        return None
    return sorted(hits, key=lambda item: item.id)[0]


def _versions(root):
    found = list(root.glob("*/desk-call/versions/*/plan.json"))
    found.extend(root.glob("desk-call/versions/*/plan.json"))
    return found


def active_version(library_dir):
    """The one desk-call version whose plan the scheduled job will render. Several, or none, is an error."""
    root = Path(library_dir)
    found = _versions(root)
    if not found and root.parent != root:
        found = _versions(root.parent)
    if not found:
        raise RouteRefused(
            f"no desk-call job under {root} (expected <skin>/desk-call/versions/<version>/plan.json)")
    by_job = {}
    for plan_path in found:
        version_dir = plan_path.parent
        job_dir = version_dir.parent.parent
        by_job.setdefault(job_dir, []).append(version_dir)
    if len(by_job) != 1:
        names = ", ".join(str(path) for path in sorted(by_job))
        raise RouteRefused(f"more than one desk-call job ({names}); leave only the active one")
    job_dir, versions = next(iter(by_job.items()))
    pointer = job_dir / "current"
    if pointer.is_file():
        name = pointer.read_text(encoding="utf-8").strip()
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise RouteRefused(f"{pointer} must name one version folder, not a path")
        chosen = job_dir / "versions" / name
        if not (chosen / "plan.json").is_file():
            raise RouteRefused(f"desk-call current names {name}, and that version has no plan.json")
        return chosen
    if len(versions) != 1:
        names = ", ".join(path.name for path in sorted(versions))
        raise RouteRefused(
            f"more than one desk-call version ({names}); write the active name in {pointer}")
    return versions[0]


def _slug(words):
    slug = re.sub(r"[^a-z0-9]+", "-", words.casefold()).strip("-")
    return (slug or "move")[:40]


def queue_move(version_dir, words, from_pose, outfit=None, cfg=None):
    """Append one pending plan row. Writes the plan file only. Does not render."""
    if not isinstance(words, str) or not words.strip():
        raise RouteRefused("words must be what he said")
    if not isinstance(from_pose, str) or not from_pose.strip():
        raise RouteRefused("from-pose must be the pose she is on")
    words = words.strip()
    from_pose = from_pose.strip()
    path = Path(version_dir) / "plan.json"
    if not path.is_file():
        raise RouteRefused(f"no plan.json in {version_dir}")
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("segments")
    if not isinstance(rows, list):
        raise RouteRefused(f"{path} segments must be a list")
    anchors = data.get("anchors") or {}
    if not isinstance(anchors, dict) or from_pose not in anchors:
        names = ", ".join(anchors) if isinstance(anchors, dict) else "none"
        raise RouteRefused(f"from-pose {from_pose} is not a pose in the desk-call plan ({names})")
    duration_s = seconds_for(cfg, "spark")
    taken = {row.get("id") for row in rows if isinstance(row, dict)}
    slug = _slug(words)
    number = 1
    while f"made-{slug}-{number:02d}" in taken:
        number += 1
    row = {
        "id": f"made-{slug}-{number:02d}",
        "kind": "spark",
        "anchorIn": from_pose,
        "anchorOut": from_pose,
        "name": words,
        "words": words,
        "prompt": apply_prompt(f"she does what he asked: {words}"),
        "durationS": duration_s,
        "state": "pending",
        "source": "make_move",
        "recipe": recipe_line(),
        "tags": {"keywords": [words], "source": "make_move", "words": words,
                 **({"outfit": outfit} if outfit else {})},
    }
    rows.append(row)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return row


def answer_move(scene, args, reported_pose, outfit, library_dir, *, force=False, cfg=None):
    """Play a ready clip when his words already fit this pose and outfit. Otherwise queue one pending row.

    force=True always queues. Make another uses that so a saved clip is not played in place of a new take.
    """
    words = args.get("words") if isinstance(args, dict) else None
    if not isinstance(words, str) or not words.strip():
        raise RouteRefused("words must be what he said")
    words = words.strip()
    pose = args.get("fromPose", reported_pose)
    if not isinstance(pose, str) or pose not in scene.anchors:
        raise RouteRefused("from-pose must be a pose she is on; the call screen has not reported one")
    match = None if force else match_clip(scene.segments.values(), words, pose, outfit)
    if match is not None:
        return {"ok": True, "queued": False, "segment": match.id, "sceneSet": scene.id,
                "context": f"Already have that: {match.name}"}
    row = queue_move(active_version(library_dir), words, pose, outfit, cfg=cfg)
    return {"ok": True, "queued": True, "segment": row["id"], "sceneSet": scene.id, "context": HOLD_ON}
