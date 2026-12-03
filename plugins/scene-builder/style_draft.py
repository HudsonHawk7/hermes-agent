"""New-style loop: draft from notes, quote a still, quote test clips, save later.

``style_draft`` writes a new ``draft-rN.json`` and returns a ``+`` / ``~`` / ``−``
diff. It never writes a saved ``vN.json``. Again writes a take file and leaves
the style file byte-for-byte unchanged. Thumbs live in ``feedback/`` so a thumb
does not edit the style file (the store refuses in-place edits).
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import NoReturn

from .force_media_core import styles
from .force_media_core.settings import SettingsError

from .errors import SceneBuilderError
from .style_notes import LOOK_WORDS, apply_notes, diff_lines

CAP_SETTING = "force_media.style_test_cap"
UNMEASURED_CAP = 2
_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SLUG = re.compile(r"[^a-z0-9]+")


def _fail_settings(exc: SettingsError) -> NoReturn:
    text = str(exc)
    status = 503 if "not set" in text or "styles_root" in text else 400
    raise SceneBuilderError(status, text) from None


def _root(cfg):
    try:
        return styles.styles_root(cfg)
    except SettingsError as exc:
        _fail_settings(exc)


def _refuse_save(args):
    if not isinstance(args, dict):
        raise SceneBuilderError(400, "body must be an object")
    if (
        args.get("save") is True
        or args.get("savedBy")
        or args.get("fromVersion") is not None
        or args.get("fromRevision") is not None
    ):
        raise SceneBuilderError(400, "style_draft cannot write a saved version", field="op")
    if args.get("status") == "saved":
        raise SceneBuilderError(400, "style_draft cannot write a saved version", field="status")


def slug_id(text):
    out = _SLUG.sub("-", (text or "").lower()).strip("-")
    return out[:48] or None


def derive_id(name, notes):
    if isinstance(name, str) and name.strip():
        got = slug_id(name)
        if not got or not _ID.match(got):
            raise SceneBuilderError(400, "name needs letters or numbers", field="name")
        return got, name.strip()
    for word in LOOK_WORDS:
        if re.search(rf"\b{word}\b", notes or "", re.I):
            return word, word.title()
    got = slug_id(notes)
    if not got or not _ID.match(got):
        raise SceneBuilderError(400, "notes are required", field="notes")
    title = (notes or "").strip().splitlines()[0][:48]
    return got, title


def _check_id(style_id):
    if not isinstance(style_id, str) or not _ID.match(style_id):
        raise SceneBuilderError(400, "id must be a lowercase slug", field="id")
    return style_id


def clip_cap(cfg, measured):
    """The 2-clip cap is only for an unmeasured fingerprint. Never invent one."""
    section = cfg.get("force_media") if isinstance(cfg, dict) else None
    raw = None
    if isinstance(section, dict) and "style_test_cap" in section:
        raw = section.get("style_test_cap")
    if raw is None:
        if not measured:
            return {
                "cap": UNMEASURED_CAP,
                "setting": CAP_SETTING,
                "off": f"{CAP_SETTING} is not set",
                "reason": "unmeasured fingerprint",
            }
        return {
            "cap": None,
            "setting": CAP_SETTING,
            "off": f"{CAP_SETTING} is not set",
            "reason": "fingerprint is measured; no cap is set",
        }
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise SceneBuilderError(
            400,
            f"{CAP_SETTING} must be a positive int or null, not {raw!r}",
            field=CAP_SETTING,
        )
    return {"cap": raw, "setting": CAP_SETTING, "off": None, "reason": "setting"}


def spark_line(quote):
    """Show the quote's own price. Never fill in a number the quote did not report."""
    spark = quote.get("spark") if isinstance(quote, dict) else None
    if not isinstance(spark, dict):
        return "not measured"
    per = spark.get("perPart")
    if isinstance(per, (int, float)) and not isinstance(per, bool):
        unit = spark.get("unit") if isinstance(spark.get("unit"), str) and spark.get("unit") else "Spark"
        return f"{per} {unit}"
    if spark.get("coveredByPlan"):
        return "covered by plan"
    reason = spark.get("reason")
    if isinstance(reason, str) and reason.strip():
        return reason.strip()
    return "not measured"


def _saved_doc(root, style_id, version=None):
    folder = root / style_id
    found = styles.saved_version_map(folder, style_id)
    if not found:
        raise SceneBuilderError(404, f"style {style_id!r} has no saved version")
    picked = version if version is not None else max(found)
    if picked not in found:
        raise SceneBuilderError(404, f"style {style_id!r} has no v{picked}")
    return copy.deepcopy(found[picked][1]), {"id": style_id, "version": picked}


def _base(cfg, based_on):
    root = _root(cfg)
    if based_on is not None:
        if isinstance(based_on, str):
            based_on = {"id": based_on}
        if not isinstance(based_on, dict) or not isinstance(based_on.get("id"), str):
            raise SceneBuilderError(400, "basedOn needs an id", field="basedOn")
        return _saved_doc(root, _check_id(based_on["id"]), based_on.get("version"))
    doc, off = styles.load_active(cfg)
    if doc is None:
        line = (off or {}).get("off") or "force_media.active_style is not set"
        raise SceneBuilderError(400, line, field="force_media.active_style")
    return copy.deepcopy(doc), {"id": doc["id"], "version": doc["version"]}


def _fresh(saved, new_id, name, based_on):
    doc = copy.deepcopy(saved)
    doc["id"] = new_id
    doc["name"] = name
    doc.pop("version", None)
    doc.pop("savedAt", None)
    doc.pop("savedBy", None)
    doc.pop("revision", None)
    doc["status"] = "draft"
    doc["basedOn"] = based_on
    doc["feedback"] = []
    return doc


def _latest_draft_path(folder: Path):
    found = []
    if not folder.is_dir():
        return None
    for path in folder.glob("draft-r*.json"):
        stem = path.stem
        if not stem.startswith("draft-r") or not stem[len("draft-r"):].isdigit():
            continue
        found.append((int(stem[len("draft-r"):]), path))
    if not found:
        return None
    return max(found)[1]


def _read_json(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SceneBuilderError(500, f"{path.name} is not valid JSON") from exc
    if not isinstance(data, dict):
        raise SceneBuilderError(500, f"{path.name} is not an object")
    return data


def feedback_path(folder: Path, revision: int) -> Path:
    return folder / "feedback" / f"r{revision}.json"


def merged_feedback(folder: Path, revision: int, doc):
    rows = list(doc.get("feedback") or [])
    path = feedback_path(folder, revision)
    if not path.is_file():
        return rows
    extra = _read_json(path).get("feedback") or []
    if not isinstance(extra, list):
        raise SceneBuilderError(500, f"feedback r{revision} is not a list")
    for row in extra:
        if row not in rows:
            rows.append(row)
    return rows


def _context(style_id, revision, lines):
    body = "\n".join(lines)
    return f"Draft {style_id} r{revision}\n{body}\nSaved style unchanged until Save."


def create_or_revise(cfg, args):
    _refuse_save(args)
    notes = args.get("notes")
    if not isinstance(notes, str) or not notes.strip():
        raise SceneBuilderError(400, "notes are required", field="notes")
    root = _root(cfg)
    passed_id = args.get("id")
    if passed_id is not None:
        style_id = _check_id(passed_id)
        name = args.get("name") if isinstance(args.get("name"), str) and args.get("name").strip() else style_id
    else:
        style_id, name = derive_id(args.get("name"), notes)
    folder = root / style_id
    latest = _latest_draft_path(folder)
    if latest is None and not passed_id and folder.is_dir() and styles.saved_version_map(folder, style_id):
        raise SceneBuilderError(
            400,
            f"style {style_id!r} is already saved; pass id to draft a revision",
            field="id",
        )
    if latest is not None:
        before = _read_json(latest)
        revision = int(latest.stem[len("draft-r"):])
        before["feedback"] = merged_feedback(folder, revision, before)
        after = apply_notes(before, notes)
        after["feedback"] = list(before.get("feedback") or [])
        after.pop("revision", None)
        after.pop("version", None)
    else:
        saved, based_on = _base(cfg, args.get("basedOn"))
        before = _fresh(saved, style_id, name.strip() if isinstance(name, str) else style_id, based_on)
        if isinstance(args.get("name"), str) and args.get("name").strip():
            before["name"] = args["name"].strip()
        after = apply_notes(before, notes)
    lines = diff_lines(before, after)
    if not lines:
        raise SceneBuilderError(400, "notes did not change the draft", field="notes")
    try:
        written = styles.draft(root, after)
    except SettingsError as exc:
        _fail_settings(exc)
    doc = _read_json(written)
    return {
        "op": "style_draft",
        "id": doc["id"],
        "name": doc.get("name"),
        "revision": doc["revision"],
        "status": "draft",
        "diff": lines,
        "context": _context(doc["id"], doc["revision"], lines),
        "avoid": list(doc.get("avoid") or []),
        "look": doc.get("look"),
        "saved": False,
    }


def record_feedback(cfg, style_id, body):
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    style_id = _check_id(style_id)
    revision = body.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise SceneBuilderError(400, "revision must be a positive int", field="revision")
    clips = body.get("clips")
    if not isinstance(clips, list) or not clips:
        raise SceneBuilderError(400, "clips are required", field="clips")
    clean = []
    for row in clips:
        if not isinstance(row, dict):
            raise SceneBuilderError(400, "each clip note must be an object", field="clips")
        thumb = row.get("thumb")
        if thumb not in ("up", "down"):
            raise SceneBuilderError(400, "thumb must be up or down", field="thumb")
        clip_n = row.get("clip")
        if not isinstance(clip_n, int) or isinstance(clip_n, bool) or clip_n < 1:
            raise SceneBuilderError(400, "clip must be a positive int", field="clip")
        chips = row.get("chips") or []
        if not isinstance(chips, list) or any(not isinstance(item, str) for item in chips):
            raise SceneBuilderError(400, "chips must be strings", field="chips")
        clean.append({"clip": clip_n, "thumb": thumb, "chips": chips})
    folder = _root(cfg) / style_id
    draft_path = folder / f"draft-r{revision}.json"
    if not draft_path.is_file():
        raise SceneBuilderError(404, f"style {style_id!r} has no draft r{revision}")
    prior = draft_path.read_bytes()
    path = feedback_path(folder, revision)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"revision": revision, "feedback": clean}, indent=2) + "\n", encoding="utf-8")
    if draft_path.read_bytes() != prior:
        raise SceneBuilderError(500, "feedback changed the style file")
    return {"id": style_id, "revision": revision, "feedback": clean, "styleUnchanged": True}


def _take_rows(folder: Path):
    taken = folder / "takes"
    rows = []
    if not taken.is_dir():
        return rows
    for path in sorted(taken.glob("take-*.json")):
        stem = path.stem[len("take-"):]
        if not stem.isdigit():
            continue
        rows.append(_read_json(path))
    return rows


def quote_take(cfg, style_id, body, quote_fn, measured=False):
    """Quote one still or one test clip. Never renders, never edits the style file."""
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    if body.get("render") or body.get("spend"):
        raise SceneBuilderError(400, "a style take quotes only; it never renders", field="kind")
    kind = body.get("kind")
    if kind not in ("still", "clip"):
        raise SceneBuilderError(400, "kind must be still or clip", field="kind")
    if not callable(quote_fn):
        raise SceneBuilderError(400, "a take needs a quote", field="kind")
    style_id = _check_id(style_id)
    folder = _root(cfg) / style_id
    revision = body.get("revision")
    if revision is None:
        latest = _latest_draft_path(folder)
        if latest is None:
            raise SceneBuilderError(404, f"style {style_id!r} has no draft")
        revision = int(latest.stem[len("draft-r"):])
    if not isinstance(revision, int) or isinstance(revision, bool):
        raise SceneBuilderError(400, "revision must be a positive int", field="revision")
    draft_path = folder / f"draft-r{revision}.json"
    if not draft_path.is_file():
        raise SceneBuilderError(404, f"style {style_id!r} has no draft r{revision}")
    prior = draft_path.read_bytes()
    rows = _take_rows(folder)
    if kind == "clip" and not any(row.get("kind") == "still" for row in rows):
        raise SceneBuilderError(400, "quote the still first", field="kind")
    cap = clip_cap(cfg, bool(measured))
    if kind == "clip":
        if cap["cap"] is None:
            raise SceneBuilderError(400, cap["off"], field=CAP_SETTING)
        clip_count = sum(1 for row in rows if row.get("kind") == "clip")
        if clip_count >= cap["cap"]:
            raise SceneBuilderError(
                400,
                f"style test is capped at {cap['cap']} clips ({cap['off'] or cap['reason']})",
                field=CAP_SETTING,
            )
    quote = quote_fn({"kind": "picture" if kind == "still" else "video", "styleId": style_id})
    if not isinstance(quote, dict):
        raise SceneBuilderError(500, "quote did not return an object")
    line = spark_line(quote)
    n = 1 + max((row.get("take") or 0 for row in rows), default=0)
    taken = folder / "takes"
    taken.mkdir(parents=True, exist_ok=True)
    path = taken / f"take-{n}.json"
    if path.exists():
        raise SceneBuilderError(409, f"{path.name} already exists")
    record = {
        "take": n,
        "kind": kind,
        "revision": revision,
        "quote": quote,
        "sparkLine": line,
        "again": bool(body.get("again")),
    }
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if draft_path.read_bytes() != prior:
        raise SceneBuilderError(500, "a take changed the style file")
    return {
        "id": style_id,
        "take": n,
        "kind": kind,
        "revision": revision,
        "sparkLine": line,
        "quote": quote,
        "again": record["again"],
        "cap": cap,
        "saved": False,
    }


def _saved_from_revision(folder: Path, revision: int) -> Path | None:
    if not folder.is_dir():
        return None
    for path in sorted(folder.glob("v*.json")):
        if path.is_file() and _read_json(path).get("fromRevision") == revision:
            return path
    return None


def save_from_draft(cfg, style_id, body):
    """GM Save. Copies the draft into a new vN.json. Does not edit the draft."""
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    saved_by = body.get("savedBy")
    if not isinstance(saved_by, str) or not saved_by.strip():
        raise SceneBuilderError(400, "savedBy is required", field="savedBy")
    revision = body.get("fromRevision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise SceneBuilderError(400, "fromRevision must be a positive int", field="fromRevision")
    style_id = _check_id(style_id)
    folder = _root(cfg) / style_id
    draft_path = folder / f"draft-r{revision}.json"
    if not draft_path.is_file():
        raise SceneBuilderError(404, f"style {style_id!r} has no draft r{revision}")
    already = _saved_from_revision(folder, revision)
    if already is not None:
        raise SceneBuilderError(
            409,
            f"draft r{revision} is already saved as {already.name}",
            field="fromRevision",
        )
    prior = draft_path.read_bytes()
    doc = _read_json(draft_path)
    doc["feedback"] = merged_feedback(folder, revision, doc)
    doc.pop("revision", None)
    doc.pop("version", None)
    doc["fromRevision"] = revision
    try:
        written = styles.save_version(_root(cfg), doc, saved_by.strip())
    except SettingsError as exc:
        _fail_settings(exc)
    if draft_path.read_bytes() != prior:
        raise SceneBuilderError(500, "Save edited the draft file")
    saved = _read_json(written)
    return {
        "id": style_id,
        "version": saved["version"],
        "saved": written.name,
        "status": "saved",
        "fromRevision": revision,
    }


def latest_view(folder: Path):
    path = _latest_draft_path(folder)
    if path is None:
        return None
    doc = _read_json(path)
    revision = int(path.stem[len("draft-r"):])
    doc["feedback"] = merged_feedback(folder, revision, doc)
    return {
        "id": doc.get("id"),
        "name": doc.get("name"),
        "revision": revision,
        "status": "draft",
        "look": doc.get("look"),
        "avoid": list(doc.get("avoid") or []),
        "feedback": doc["feedback"],
        "takes": _take_rows(folder),
    }
