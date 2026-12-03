"""Refine a result we already made. Edit, again, or a clip quote. No second render path.

A clip is priced through ``quote_scene`` before any receipt is written. Always-do
writes a new style draft and never edits a saved version. ``doing`` is not a group.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from .force_media_core import styles
from .force_media_core.settings import SettingsError
from .force_media_core.sent_recipe import list_results

from .errors import SceneBuilderError
from . import quote as quote_mod

SCHEMA = "force.scene.refine.v1"
KINDS = ("edit", "again", "clip")
REFINE_GROUPS = ("place", "outfit", "action", "mood")
CLIP_SECONDS_SHOWN = 5
H3_I2V = "minimax-h3-i2v"


def find_result(root, result_id):
    if not isinstance(result_id, str) or not result_id.strip():
        raise SceneBuilderError(400, "resultId is required", field="resultId")
    wanted = result_id.strip()
    for row in list_results(root):
        if row.get("id") == wanted:
            return row
    raise SceneBuilderError(404, f"no result {wanted}", field="resultId")


def _chips(body):
    raw = body.get("chips")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SceneBuilderError(400, "chips must be an object", field="chips")
    out = {}
    for key, value in raw.items():
        if key == "doing":
            raise SceneBuilderError(400, "doing is not a chip group; use action", field="group")
        if key not in REFINE_GROUPS:
            raise SceneBuilderError(400, f"unknown refine group {key}", field="group")
        if not isinstance(value, str) or not value.strip():
            raise SceneBuilderError(400, "chip label is empty", field="label")
        out[key] = " ".join(value.split())
    return out


def _typed(body):
    raw = body.get("typed")
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise SceneBuilderError(400, "typed must be a string", field="typed")
    return " ".join(raw.split())


def _prompt(chips, typed):
    parts = [chips[key] for key in REFINE_GROUPS if key in chips]
    if typed:
        parts.append(typed)
    text = ", ".join(parts).strip()
    if not text:
        raise SceneBuilderError(400, "pick a chip or type a change", field="prompt")
    return text


def _apply(config, text, kind):
    """Style the chip prompt. An unset style stays off and names the setting."""
    if not isinstance(config, dict):
        return text, {"off": styles.OFF_LINE}
    try:
        style, record = styles.load_active(config)
    except SettingsError as exc:
        raise SceneBuilderError(503, str(exc), field=styles.OFF_SETTING) from None
    if style is None:
        return text, record
    try:
        styled, _negative = styles.apply_style(text, style, {}, kind=kind)
    except styles.StyleRefused as exc:
        raise SceneBuilderError(400, str(exc), field="prompt") from None
    except SettingsError as exc:
        raise SceneBuilderError(503, str(exc), field=styles.OFF_SETTING) from None
    return styled, record


def _request(row, kind, chips, typed, prompt, confirmed, style_record):
    request = {
        "schema": SCHEMA,
        "kind": kind,
        "resultId": row.get("id"),
        "refinedFrom": row.get("id"),
        "reference": row.get("name"),
        "sourceName": row.get("name"),
        "prompt": prompt,
        "chips": chips,
        "typed": typed or None,
        "confirmed": bool(confirmed),
        "style": style_record,
        "engine": (
            {"kind": "video", "provider": "sogni", "model": H3_I2V}
            if kind == "clip"
            else {"kind": "picture"}
        ),
    }
    return request


def _clip_quote(body, row, prompt, *, limits, estimator, config):
    engine = body.get("engine") if isinstance(body.get("engine"), dict) else {}
    seconds = body.get("seconds")
    if seconds is None:
        seconds = engine.get("seconds")
    if seconds is None:
        seconds = CLIP_SECONDS_SHOWN
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds <= 0:
        raise SceneBuilderError(400, "seconds is required to price a clip", field="seconds")
    quote_body = {
        "kind": "video",
        "prompt": prompt,
        "engine": {
            "model": H3_I2V,
            "provider": "sogni",
            "seconds": seconds,
        },
        "parts": 1,
    }
    # The original file is the reference. Pass its name, never the folder.
    return quote_mod.quote_scene(
        quote_body,
        limits=limits,
        estimator=estimator,
        config=config,
        image_ref=row.get("name"),
    )


def refine_scene(body, *, results_root, limits=None, estimator=None, config=None):
    """Price a clip before writing. Edit and again write a receipt, not a render."""
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    kind = body.get("kind")
    if kind not in KINDS:
        raise SceneBuilderError(400, "kind must be edit, again, or clip", field="kind")
    if body.get("group") == "doing" or (isinstance(body.get("chips"), dict) and "doing" in body["chips"]):
        raise SceneBuilderError(400, "doing is not a chip group; use action", field="group")
    row = find_result(results_root, body.get("resultId"))
    chips = _chips(body)
    typed = _typed(body)
    plain = _prompt(chips, typed)
    style_kind = "video" if kind == "clip" else "picture"
    prompt, style_record = _apply(config, plain, style_kind)
    confirmed = bool(body.get("confirmed"))
    request = _request(row, kind, chips, typed, prompt, confirmed, style_record)
    if kind == "clip" and not confirmed:
        quote = _clip_quote(body, row, prompt, limits=limits, estimator=estimator, config=config)
        return {"quoted": True, "wrote": False, "kind": kind, "quote": quote, "request": request}
    quote = None
    if kind == "clip":
        quote = _clip_quote(body, row, prompt, limits=limits, estimator=estimator, config=config)
        reason = (quote.get("spark") or {}).get("reason")
        if reason:
            return {"quoted": True, "wrote": False, "kind": kind, "quote": quote, "request": request}
        request["quote"] = {
            "model": quote.get("model"),
            "spark": quote.get("spark"),
            "imageRef": quote.get("imageRef"),
        }
    receipt = _write_receipt(results_root, request)
    return {
        "quoted": kind == "clip",
        "wrote": True,
        "kind": kind,
        "receipt": receipt.name,
        "quote": quote,
        "request": request,
    }


def _write_receipt(root, request):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(request.get("resultId") or "result"))
    path = root / f"refine-{safe_id}-{stamp}.json"
    if path.exists():
        raise SceneBuilderError(409, f"refusing to edit {path.name} in place", field="receipt")
    path.write_text(json.dumps(request, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _append_always(doc, line):
    always = [row for row in (doc.get("always") or []) if isinstance(row, dict)]
    if any(str(row.get("text") or "").strip().lower() == line.lower() for row in always):
        doc["always"] = always
        return doc
    always.append({"text": line, "source": "refine", "kind": "both"})
    doc["always"] = always
    return doc


def _fail_style(exc: SettingsError) -> None:
    text = str(exc)
    status = 503 if "not set" in text or "styles_root" in text or "must be an absolute path" in text else 400
    raise SceneBuilderError(status, text) from None


def always_do(cfg, body):
    """Append one line as a new draft. A saved vN.json is left byte-for-byte alone."""
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    if body.get("group") == "doing":
        raise SceneBuilderError(400, "doing is not a chip group; use action", field="group")
    line = body.get("line")
    if not isinstance(line, str) or not line.strip():
        raise SceneBuilderError(400, "line is required", field="line")
    line = " ".join(line.split())
    if len(line) > 200:
        raise SceneBuilderError(400, "line is too long", field="line")
    try:
        root = styles.styles_root(cfg)
        active, _off = styles.load_active(cfg)
    except SettingsError as exc:
        _fail_style(exc)
    if active:
        doc = dict(active)
        version = doc.pop("version", None)
        doc.pop("savedAt", None)
        doc.pop("savedBy", None)
        doc.pop("status", None)
        if version:
            doc["basedOn"] = {"id": active.get("id"), "version": version}
    else:
        raise SceneBuilderError(503, styles.OFF_LINE, field=styles.OFF_SETTING)
    saved_before = {
        path: path.read_bytes()
        for path in (root / str(doc.get("id"))).glob("v*.json")
    } if (root / str(doc.get("id"))).is_dir() else {}
    _append_always(doc, line)
    try:
        written = styles.draft(root, doc)
    except SettingsError as exc:
        _fail_style(exc)
    for path, blob in saved_before.items():
        if path.read_bytes() != blob:
            raise SceneBuilderError(500, f"saved style {path.name} was edited", field="style")
    drafted = json.loads(written.read_text(encoding="utf-8"))
    return {
        "op": "style_draft",
        "id": drafted.get("id"),
        "revision": drafted.get("revision"),
        "status": "draft",
        "saved": False,
        "line": line,
    }
