"""Slice 3: quote the swatch-batch Spark total first, then one confirmed run.

A run without a prior quote is refused. Unknown fingerprints omit total (never 0)
and cannot run. Clips never write under Projects/Repos. Live render is a later gate on probe.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .force_media_core import styles
from .errors import SceneBuilderError
from .quote import lora_fingerprint, quote_scene
from .recipes import PINNED_LORAS

SCHEMA_QUOTE = "force.swatch-quote.v1"
SCHEMA_LEDGER = "force.swatch-ledger.v1"
SCHEMA_RESULT = "force.swatch-result.v1"

I2V = "minimax-h3-i2v"
T2V = "minimax-h3-t2v"
R2V = "minimax-h3-r2v-balanced"
FLF2V = "minimax-h3-flf2v"

SWATCH_SEED = 20261104
SWATCH_SIZE = [768, 1344]
SWATCH_SECONDS = 10
SWATCH_PROMPT = "A person in a sunlit room, natural movement, looking toward the camera."
SWATCH_NEGATIVE = "slow motion, music, lyrics"

REALISM_PEOPLE = {
    "id": "h3-realism-people",
    "name": "Realism (People)",
    "strength": 0.8,
    "nsfw": False,
    "trigger": "r34l1sm",
}

def _copy_loras(rows):
    return [dict(row) for row in rows]


def _mix():
    return _copy_loras(PINNED_LORAS)


def _lora(item_id):
    for row in _mix():
        if row["id"] == item_id:
            return dict(row)
    raise SceneBuilderError(500, f"pinned mix is missing {item_id}", field="loras")


def _motion_loras():
    return [_lora("h3-better-motion"), _lora("h3-vbvr-video-reasoning")]


def _engine(model, loras):
    return {
        "provider": "sogni",
        "family": "minimax-h3",
        "model": model,
        "loras": _copy_loras(loras),
        "seconds": SWATCH_SECONDS,
        "clipSeconds": SWATCH_SECONDS,
        "filter": False,
        "noFilter": True,
    }


def compose_prompt(prompt_style=None, audio=False):
    """Catalog line only. The active style is applied at quote, not stored here."""
    parts = [SWATCH_PROMPT]
    style = str(prompt_style or "").strip()
    if style:
        parts.append(style)
    return ", ".join(parts)


def _item(kind, item_id, label, model, loras, prompt_style=None):
    audio = False
    prompt = compose_prompt(prompt_style, audio)
    return {
        "id": item_id,
        "kind": kind,
        "label": label,
        "engine": _engine(model, loras),
        "audio": audio,
        "promptStyle": prompt_style,
        "prompt": prompt,
        "negativePrompt": SWATCH_NEGATIVE,
        "seed": SWATCH_SEED,
        "size": list(SWATCH_SIZE),
        "fps": None,
        "seconds": SWATCH_SECONDS,
    }


def catalog():
    mix = _mix()
    motion = _motion_loras()
    # mix is the pinned H3 stack; Looks that keep Spark measurable reuse it.
    looks = [
        _item("look", "look-his-mix", "His mix", I2V, mix),
        _item("look", "look-real", "Real", I2V, [REALISM_PEOPLE]),
        _item("look", "look-anime", "Anime", I2V, motion, "anime, cel shaded"),
        _item("look", "look-cinematic", "Cinematic", I2V, mix, "cinematic lighting, film still"),
        _item("look", "look-soft-glow", "Soft glow", I2V, mix, "warm glow, diffused light"),
        _item("look", "look-action", "Action", I2V, mix, "athletic natural movement"),
    ]
    modes = [
        _item("mode", "mode-i2v", "i2v", I2V, []),
        _item("mode", "mode-t2v", "t2v", T2V, []),
        _item("mode", "mode-r2v-balanced", "r2v-balanced", R2V, []),
        _item("mode", "mode-flf2v", "flf2v", FLF2V, []),
    ]
    loras = [
        _item("lora", "lora-h3-mystic-xxx-v5", "h3-mystic-xxx-v5", I2V, [_lora("h3-mystic-xxx-v5")]),
        _item("lora", "lora-h3-better-motion", "h3-better-motion", I2V, [_lora("h3-better-motion")]),
        _item("lora", "lora-h3-vbvr-video-reasoning", "h3-vbvr-video-reasoning", I2V, [_lora("h3-vbvr-video-reasoning")]),
        _item("lora", "lora-h3-realism-people", "h3-realism-people", I2V, [REALISM_PEOPLE]),
    ]
    return looks + modes + loras


REPOS_WRITE_PREFIX = "c:/users/judso/projects/repos"


def refuse_repos_write(path, field="swatchRoot"):
    candidates = [str(path or "")]
    try:
        candidates.append(str(Path(path).resolve()))
    except (OSError, RuntimeError, ValueError):
        pass
    for text in candidates:
        normalized = text.replace("\\", "/").lower()
        if normalized.startswith(REPOS_WRITE_PREFIX) or f"/{REPOS_WRITE_PREFIX}" in normalized:
            raise SceneBuilderError(
                400,
                "swatch clips never write under Projects/Repos",
                field=field,
            )


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _item_by_id(items):
    return {row["id"]: row for row in items}


def _require_audio(item):
    if "audio" not in item:
        raise SceneBuilderError(400, "audio is a recipe field, never a silent default", field="audio")


def _validate_item(item):
    if not item.get("id"):
        raise SceneBuilderError(400, "swatch id is required", field="id")
    _require_audio(item)
    if not item.get("engine"):
        raise SceneBuilderError(400, "engine is required", field="engine")


def _catalog_hash(items):
    payload = []
    for row in items:
        payload.append(
            {
                "id": row["id"],
                "kind": row.get("kind"),
                "model": (row.get("engine") or {}).get("model"),
                "loras": lora_fingerprint(row.get("engine") or {}),
                "seconds": (row.get("engine") or {}).get("seconds"),
                "audio": row.get("audio"),
                "seed": row.get("seed"),
                "size": row.get("size"),
                "prompt": row.get("prompt"),
            }
        )
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _quote_id(catalog_hash):
    return "q_" + catalog_hash[:16]


def _root(swatch_dir):
    if swatch_dir is None:
        raise SceneBuilderError(503, "scene_builder.swatch_root is not set in this profile's config.yaml",
                                field="scene_builder.swatch_root")
    root = Path(swatch_dir)
    refuse_repos_write(root)
    return root


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _quoted_items(body, source):
    wanted = body.get("ids") if isinstance(body, dict) else None
    if wanted is None:
        items = list(source)
    else:
        if not isinstance(wanted, list) or wanted == []:
            raise SceneBuilderError(400, "ids must be a non-empty list when sent", field="ids")
        by_id = _item_by_id(source)
        items = []
        for item_id in wanted:
            row = by_id.get(item_id)
            if row is None:
                raise SceneBuilderError(400, f"unknown swatch id {item_id}", field="ids")
            items.append(row)
    for row in items:
        _validate_item(row)
    return items


def _spark_for(item):
    quoted = quote_scene({"engine": item["engine"], "parts": 1, "kind": "swatch"})
    spark = quoted.get("spark") or {}
    if "total" in spark:
        return {"total": spark["total"], "unit": spark.get("unit") or "premiumSpark", "perPart": spark.get("perPart")}
    return None


def quote_batch(body=None, *, swatch_dir=None, items=None, config=None):
    body = body or {}
    root = _root(swatch_dir)
    source = items if items is not None else catalog()
    selected = _quoted_items(body, source)
    style, record = styles.load_active(config or {})
    quoted_at = _now()
    rows = []
    unknown = []
    total = 0
    all_known = True
    for item in selected:
        spark = _spark_for(item)
        prompt = item["prompt"]
        style_record = record
        if style is not None:
            prompt, _negative = styles.apply_style(
                prompt, style, {"supports_negative_prompt": False})
            style_record = {"id": style["id"], "version": style["version"]}
        row = {
            "id": item["id"],
            "kind": item.get("kind"),
            "label": item.get("label"),
            "model": item["engine"]["model"],
            "loras": _copy_loras(item["engine"].get("loras") or []),
            "audio": item["audio"],
            "prompt": prompt,
            "style": style_record,
            "negativePrompt": item.get("negativePrompt") or SWATCH_NEGATIVE,
            "seed": item.get("seed"),
            "size": item.get("size"),
            "fps": item.get("fps"),
            "seconds": item.get("seconds") or item["engine"].get("seconds"),
            "engine": item["engine"],
            "path": None,
            "quotedAt": quoted_at,
        }
        if spark is None:
            all_known = False
            unknown.append({"id": item["id"], "reason": "fingerprint not in measured table"})
        else:
            row["sparkQuoted"] = spark["total"]
            total += spark["total"]
        rows.append(row)
    catalog_hash = _catalog_hash(selected)
    quote_id = _quote_id(catalog_hash)
    spark_block = {"unit": "premiumSpark"}
    if all_known:
        spark_block["total"] = total
        spark_block["perClip"] = [row.get("sparkQuoted") for row in rows]
    quote = {
        "schema": SCHEMA_QUOTE,
        "id": quote_id,
        "catalogHash": catalog_hash,
        "quotedAt": quoted_at,
        "readyToRun": all_known,
        "spark": spark_block,
        "unknown": unknown,
        "items": rows,
    }
    ledger = {
        "schema": SCHEMA_LEDGER,
        "quoteId": quote_id,
        "status": "quoted" if all_known else "quoted-incomplete",
        "catalogHash": catalog_hash,
        "quotedAt": quoted_at,
        "spark": dict(spark_block),
        "rows": [
            {
                "id": row["id"],
                "kind": row.get("kind"),
                "label": row.get("label"),
                "model": row["model"],
                "loras": row["loras"],
                "quotedAt": quoted_at,
                "path": None,
                **({"sparkQuoted": row["sparkQuoted"]} if "sparkQuoted" in row else {}),
            }
            for row in rows
        ],
    }
    _write_json(root / "quotes" / f"{quote_id}.json", quote)
    _write_json(root / "LEDGER.json", ledger)
    return quote


def load_quote(quote_id, *, swatch_dir=None):
    if not quote_id:
        raise SceneBuilderError(400, "quoteId is required", field="quoteId")
    root = _root(swatch_dir)
    path = root / "quotes" / f"{quote_id}.json"
    if not path.is_file():
        raise SceneBuilderError(409, "a run without a prior quote is refused", field="quoteId")
    return json.loads(path.read_text(encoding="utf-8"))


def load_ledger(*, swatch_dir=None):
    root = _root(swatch_dir)
    path = root / "LEDGER.json"
    if not path.is_file():
        raise SceneBuilderError(404, "no swatch ledger yet", field="ledger")
    return json.loads(path.read_text(encoding="utf-8"))


def default_renderer(item, dest_mp4):
    raise SceneBuilderError(
        409,
        "live swatch render is a later gate on probe",
        field="renderer",
    )


def _kind_folder(kind):
    return {"look": "looks", "mode": "modes", "lora": "loras"}.get(kind, "other")


def _sent_recipe(item, quote_id, spark_quoted, spark_charged):
    sent = {
        "model": item["model"],
        "loras": _copy_loras(item.get("loras") or []),
        "prompt": item["prompt"],
        "negativePrompt": item.get("negativePrompt") or SWATCH_NEGATIVE,
        "seed": item.get("seed"),
        "size": item.get("size"),
        "fps": item.get("fps"),
        "duration": item.get("seconds"),
        "audio": item["audio"],
        "style": item.get("style"),
    }
    result = {
        "schema": SCHEMA_RESULT,
        "id": item["id"],
        "kind": item.get("kind"),
        "quoteId": quote_id,
        "sent": sent,
    }
    if spark_quoted is not None:
        result["sparkQuoted"] = spark_quoted
    if spark_charged is not None:
        result["sparkCharged"] = spark_charged
    return result


def run_batch(body=None, *, swatch_dir=None, renderer=None, config=None):
    body = body or {}
    root = _root(swatch_dir)
    style, record = styles.load_active(config or {})
    quote_id = body.get("quoteId")
    if not quote_id:
        raise SceneBuilderError(400, "quoteId is required", field="quoteId")
    if body.get("confirm") is not True:
        raise SceneBuilderError(400, "confirm must be true to run the quoted batch", field="confirm")
    quote = load_quote(quote_id, swatch_dir=root)
    if not quote.get("readyToRun") or "total" not in (quote.get("spark") or {}):
        raise SceneBuilderError(
            409,
            "batch Spark total is unknown; will not invent Spark",
            field="spark",
        )
    expected = body.get("expectedTotal")
    if expected is not None and expected != quote["spark"]["total"]:
        raise SceneBuilderError(409, "expectedTotal does not match the quote", field="expectedTotal")
    ledger_path = root / "LEDGER.json"
    ledger = load_ledger(swatch_dir=root) if ledger_path.is_file() else None
    if ledger and ledger.get("quoteId") == quote_id and ledger.get("status") == "completed":
        if body.get("replace") is not True:
            raise SceneBuilderError(409, "this quoted batch already ran", field="quoteId")
    render = renderer or default_renderer
    ledger = {
        "schema": SCHEMA_LEDGER,
        "quoteId": quote_id,
        "status": "running",
        "catalogHash": quote["catalogHash"],
        "quotedAt": quote["quotedAt"],
        "spark": dict(quote["spark"]),
        "rows": [],
    }
    written = []
    try:
        for raw in quote["items"]:
            item = dict(raw)
            if style is not None:
                item["prompt"], _negative = styles.apply_style(
                    item.get("prompt") or "", style, {"supports_negative_prompt": False})
                item["style"] = {"id": style["id"], "version": style["version"]}
            else:
                item["style"] = record
            folder = root / _kind_folder(item.get("kind"))
            dest = folder / f"{item['id']}.mp4"
            refuse_repos_write(dest, field="path")
            if dest.exists() and body.get("replace") is not True:
                raise SceneBuilderError(409, f"{item['id']} already has a clip", field="path")
            out = render(item, dest) or {}
            spark_charged = out.get("sparkCharged")
            recipe = _sent_recipe(item, quote_id, item.get("sparkQuoted"), spark_charged)
            recipe_path = folder / f"{item['id']}.json"
            _write_json(recipe_path, recipe)
            rel = dest.relative_to(root).as_posix()
            row = {
                "id": item["id"],
                "kind": item.get("kind"),
                "label": item.get("label"),
                "model": item["model"],
                "loras": item.get("loras") or [],
                "path": rel,
                "quotedAt": item.get("quotedAt") or quote["quotedAt"],
            }
            if "sparkQuoted" in item:
                row["sparkQuoted"] = item["sparkQuoted"]
            if spark_charged is not None:
                row["sparkCharged"] = spark_charged
            ledger["rows"].append(row)
            written.append(rel)
        ledger["status"] = "completed"
        ledger["completedAt"] = _now()
        _write_json(ledger_path, ledger)
    except Exception:
        ledger["status"] = "failed"
        _write_json(ledger_path, ledger)
        raise
    return {"quoteId": quote_id, "status": "completed", "clips": written, "ledger": ledger}
