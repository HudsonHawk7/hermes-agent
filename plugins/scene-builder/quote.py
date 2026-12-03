"""Quote Spark per part from a measured table. Unknown fingerprints have no estimate (never 0).

Quote takes ``engine`` + ``parts``. Kind is not mapped to a model.
"""
from . import cast as cast_mod
from .errors import SceneBuilderError
from .force_media_core.cast_roster import DISPLAY_NAMES
from .force_media_core.measured_spark import MEASURED_SPARK
from .limits import seconds_on_grid

import math

MAX_PARTS = 20


def require_engine(body):
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    engine = body.get("engine")
    if not isinstance(engine, dict) or not engine:
        raise SceneBuilderError(400, "missing required field: engine", field="engine")
    resolve_model(engine)
    return engine


def resolve_model(engine):
    model = str(engine.get("model") or "").strip()
    if model:
        return model
    mode = str(engine.get("mode") or "").strip()
    ids = engine.get("modelIds") if isinstance(engine.get("modelIds"), dict) else {}
    mapped = str(ids.get(mode) or "").strip()
    if mapped:
        return mapped
    raise SceneBuilderError(400, "missing required field: engine.model", field="engine.model")


def resolve_seconds(engine):
    """A clip length in seconds: a whole number, or a 2-decimal grid length the CLI delivers (e.g. 10.12)."""
    raw = engine.get("seconds")
    if raw is None:
        raw = engine.get("clipSeconds")
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise SceneBuilderError(400, "engine.seconds must be a number", field="engine.seconds")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise SceneBuilderError(400, "engine.seconds must be a number", field="engine.seconds")
    if value <= 0 or value != value:
        raise SceneBuilderError(400, "engine.seconds must be more than 0", field="engine.seconds")
    return int(value) if value.is_integer() else round(value, 2)


def parse_parts(body):
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    if "parts" not in body or body["parts"] is None:
        return 1
    parts = body["parts"]
    if isinstance(parts, bool) or not isinstance(parts, int):
        raise SceneBuilderError(400, "parts must be an integer 1..20", field="parts")
    if parts < 1 or parts > MAX_PARTS:
        raise SceneBuilderError(400, "parts must be an integer 1..20", field="parts")
    return parts


def _needs_ref(model):
    """i2v refuses a quote with no face. The model name is the signal (minimax-h3-i2v); not a kind table."""
    return "i2v" in str(model or "").lower()


def _ref_ids(body):
    refs = body.get("refs") if isinstance(body, dict) else None
    if not isinstance(refs, list):
        return []
    return [str(item).strip() for item in refs if str(item).strip()]


def _display_name(character_id):
    return DISPLAY_NAMES.get(character_id, character_id)


def missing_face_hold(cfg, refs):
    """A named hold for an i2v ref that cannot become a ``--ref``. None when there are no refs, and when
    every ref has a face file.

    A non-empty ref list with ``cast_root`` unset is a hold on the setting, using ``face_path``'s own
    words: no folder means the face was never looked up, and the estimator would call the CLI with no
    ``--ref``. A set root with a missing file names the person and the setting the face lives under,
    never the folder path (Critiquo FAIL on PR 228 @ c84d779: the Spark line printed S:/...). Either way
    the estimator must not run — MiniMax answers a missing ``--ref`` with its own argv error.
    """
    ids = [str(item).strip() for item in (refs or []) if str(item).strip()]
    if not ids:
        return None
    root = cast_mod.cast_root_of(cfg)
    if root is None:
        try:
            cast_mod.face_path(cfg, ids[0])
        except SceneBuilderError as exc:
            return str(exc)
        return f"{cast_mod.PREFIX}.cast_root is not set in this profile's config.yaml"
    missing = []
    for cid in ids:
        try:
            cast_mod.face_path(cfg, cid)
        except SceneBuilderError as exc:
            if exc.status != 404:
                raise
            missing.append(_display_name(cid))
    if not missing:
        return None
    who = " and ".join(missing)
    noun = "face" if len(missing) == 1 else "faces"
    return f"no {noun} for {who} in {cast_mod.PREFIX}.cast_root"


def lora_fingerprint(engine):
    loras = engine.get("loras") or []
    if not isinstance(loras, list):
        raise SceneBuilderError(400, "engine.loras must be a list", field="engine.loras")
    out = []
    for item in loras:
        if not isinstance(item, dict):
            raise SceneBuilderError(400, "engine.loras entries must be objects", field="engine.loras")
        lid = str(item.get("id") or "").strip()
        if not lid:
            raise SceneBuilderError(400, "engine.loras id is missing", field="engine.loras")
        try:
            strength = round(float(item.get("strength")), 3)
        except (TypeError, ValueError):
            raise SceneBuilderError(400, "engine.loras strength must be a number", field="engine.loras")
        out.append((lid, strength))
    return tuple(out)


def frames_for(grid, seconds):
    """The frame count the CLI renders for ``--duration seconds`` on this grid: its own rounding
    (sogni-agent miniMaxH3FramesForDuration: nearest step, clamped), so two lengths that land on the same
    frames are the same render and the same measured cost."""
    fps, lo, step = grid["fps"], grid["framesMin"], grid["framesStep"]
    hi = lo + (len(grid["durations"]) - 1) * step
    wanted = float(seconds) * fps
    return max(lo, min(hi, lo + int(math.floor((wanted - lo) / step + 0.5)) * step))


def measured_for(model, seconds, fingerprint, grid=None):
    """The measured row for this exact mix at ``seconds``, or at any measured length that renders the same
    frames on the model's grid. ``(spark, measured_seconds)`` or ``(None, None)``; never a formula."""
    direct = MEASURED_SPARK.get((model, seconds, fingerprint))
    if direct is not None:
        return direct, seconds
    if grid is None or not grid.get("durations"):
        return None, None
    frames = frames_for(grid, seconds)
    for (row_model, row_seconds, row_fp), spark in MEASURED_SPARK.items():
        if row_model == model and row_fp == fingerprint and frames_for(grid, row_seconds) == frames:
            return spark, row_seconds
    return None, None


def quote_scene(body, *, limits=None, estimator=None, config=None, image_ref=None):
    """``limits(model)`` is the CLI grid reader (scene_builder.limits.model_limits) and ``estimator(engine,
    seconds, refs)`` the CLI cost estimate; both are optional so quote stays a pure table lookup without them.

    ``config`` is the profile config. An i2v scene whose face cannot resolve (nobody tapped, no face
    file, or ``cast_root`` unset) is a named hold before the measured row and before the estimator.
    A measured price must not turn Send on for a scene we cannot send. Without ``config``, quote
    cannot see the disk, so the missing-file and unset-root holds stay with the caller; the nobody
    tapped hold does not need the disk."""
    engine = require_engine(body)
    parts = parse_parts(body)
    kind = str(body.get("kind") or "").strip() or None
    model = resolve_model(engine)
    provider = str(engine.get("provider") or "sogni").strip() or "sogni"
    seconds = resolve_seconds(engine)
    fingerprint = lora_fingerprint(engine)
    spark = {
        "unit": "premiumSpark",
        "coveredByPlan": False,
        "parts": parts,
    }
    clip = None
    grid = None
    if kind != "picture" and limits is not None:
        try:
            grid = limits(model)
        except SceneBuilderError as exc:
            clip = {"durations": None, "reason": str(exc)}
        else:
            clip = {"durations": grid["durations"], "fps": grid["fps"],
                    "secondsMin": grid["secondsMin"], "secondsMax": grid["secondsMax"],
                    "delivered": seconds_on_grid(grid, seconds) if seconds is not None else None}
    if kind == "picture":
        spark["coveredByPlan"] = True
    elif seconds is not None:
        # Face holds first, including on a measured row. 10 s of his mix has a price; a scene whose
        # face cannot resolve still must not quote, or Send stays on for a clip we cannot send.
        # A swatch prices a look, not a person, so it has no face to resolve.
        # image_ref is a picture we already made. It is the clip reference, not a cast face.
        if kind != "swatch" and _needs_ref(model) and not _ref_ids(body) and not image_ref:
            spark["reason"] = "i2v needs a face (tap Who) before a quote"
        else:
            hold = missing_face_hold(config, _ref_ids(body)) if kind != "swatch" and _needs_ref(model) and config is not None and not image_ref else None
            if hold:
                # A tapped roster id with no face file, or a tapped id when cast_root is unset.
                # Name the person or the setting; do not price it and do not call the estimator.
                spark["reason"] = hold
        if "reason" not in spark:
            measured, measured_at = measured_for(model, seconds, fingerprint, grid)
            if measured is not None:
                spark["perPart"] = measured
                spark["total"] = measured * parts
                spark["source"] = "measured"
                spark["measuredAt"] = measured_at
            elif estimator is not None:
                # A grid length is fractional; sogni-agent 3.60.4 rejects a fractional --duration, so the
                # estimate is asked for the frame count the grid already named for this length.
                frames = clip.get("delivered", {}).get("frames") if isinstance(clip, dict) and isinstance(clip.get("delivered"), dict) else None
                est = estimator(engine, seconds, body.get("refs") or [], frames)
                spark["source"] = est.get("source")
                if est.get("spark") is not None:
                    per_part = est["spark"]
                    spark["perPart"] = int(per_part) if float(per_part).is_integer() else round(per_part, 2)
                    spark["total"] = round(spark["perPart"] * parts, 2)
                else:
                    spark["reason"] = est.get("reason") or "no estimate"
    quoted = {
        "provider": provider,
        "model": model,
        "loras": list(engine.get("loras") or []),
        "parts": parts,
        "seconds": seconds,
        "kind": kind,
        "spark": spark,
        "clip": clip,
        "engine": engine,
    }
    if image_ref:
        quoted["imageRef"] = image_ref
    return quoted
