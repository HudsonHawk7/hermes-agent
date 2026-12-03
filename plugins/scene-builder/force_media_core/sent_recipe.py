"""The one writer for the recipe beside every output (`force.scene.sent.v1`).

`clip.mp4` gets `clip.json` beside it with what was actually sent to the
renderer: model, LoRAs in order with strengths and triggers, prompt,
negative prompt, seed, size, fps, duration, audio, and the style that
was applied (id and version, or the named off line). Fields are copied, never
invented: anything the renderer was not given stays None. A media file with
no sidecar is `recipe missing`.

Both the scene builder (send/quote) and the Sogni video path write through
here, so there is exactly one shape on disk.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "force.scene.sent.v1"
MEDIA_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".png", ".jpg", ".jpeg", ".webp"}
SENT_FIELDS = (
    "model",
    "loras",
    "prompt",
    "negativePrompt",
    "seed",
    "size",
    "fps",
    "duration",
    "audio",
)
_SECRET_KEYS = frozenset({"token", "password", "pat", "secret", "bearer", "apikey"})


class SentRecipeError(ValueError):
    """A sent recipe that cannot be written: wrong shape or a secret inside it."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


def refuse_secret_keys(obj, path=""):
    """Refuse any key that names a secret, at any depth. Never writes secrets beside a clip."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            here = f"{path}.{key}" if path else str(key)
            normalized = str(key).lower().replace("-", "").replace("_", "")
            if normalized in _SECRET_KEYS:
                raise SentRecipeError(f"refusing secret field {here}", field=here)
            refuse_secret_keys(value, here)
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            refuse_secret_keys(value, f"{path}[{index}]")


def sidecar_path(output_path):
    path = Path(output_path)
    if path.suffix.lower() == ".json":
        return path
    return path.with_suffix(".json")


def copy_lora(item):
    """One LoRA row as sent: id and strength, plus trigger/name when the source had them."""
    if not isinstance(item, dict):
        raise SentRecipeError("engine.loras entries must be objects", field="engine.loras")
    row = {"id": item.get("id"), "strength": item.get("strength")}
    if "trigger" in item:
        row["trigger"] = item["trigger"]
    if "name" in item:
        row["name"] = item["name"]
    return row


def sent_recipe(*, model=None, loras=None, prompt=None, negative_prompt=None, seed=None, size=None,
                fps=None, duration=None, audio=None, style=None):
    """Build the recipe as sent. LoRA order is preserved; missing fields stay None."""
    if loras is None:
        loras = []
    if not isinstance(loras, list):
        raise SentRecipeError("engine.loras must be a list", field="engine.loras")
    sent = {
        "schema": SCHEMA,
        "model": model or None,
        "loras": [copy_lora(item) for item in loras],
        "prompt": prompt,
        "negativePrompt": negative_prompt,
        "seed": seed,
        "size": size,
        "fps": fps,
        "duration": duration,
        "audio": audio,
    }
    if style is not None:
        sent["style"] = style
    refuse_secret_keys(sent)
    return sent


def write_sent_recipe(output_path, sent):
    """The one writer. Dest is the output file (`clip.mp4`) or the sidecar path itself."""
    if not isinstance(sent, dict):
        raise SentRecipeError("sent recipe must be an object")
    if sent.get("schema") != SCHEMA:
        raise SentRecipeError(f"sent recipe schema must be {SCHEMA}", field="schema")
    refuse_secret_keys(sent)
    path = sidecar_path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sent, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def write_sent_receipt(root, sent, when=None):
    """A receipt in the results folder when a send has no output file yet."""
    stamp = (when or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%S%fZ")
    return write_sent_recipe(Path(root) / f"{stamp}.json", sent)


def read_sent_recipe(path):
    """The recipe beside an output, or None when it is absent, unreadable or not this schema."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return None
    return data


def _posix(path):
    return str(path).replace("\\", "/")


def list_results(root):
    """Newest first. Media without JSON is recipeMissing. JSON-only receipts are included."""
    root = Path(root)
    if not root.is_dir():
        return []
    items = []
    claimed = set()
    for media in root.iterdir():
        if not media.is_file() or media.suffix.lower() not in MEDIA_SUFFIXES:
            continue
        side = sidecar_path(media)
        recipe = read_sent_recipe(side) if side.is_file() else None
        rec = {
            "id": media.stem,
            "name": media.name,
            "path": _posix(media),
            "mtime": media.stat().st_mtime,
            "recipe": recipe,
            "recipeMissing": recipe is None,
        }
        if side.is_file():
            rec["sidecar"] = _posix(side)
            claimed.add(side.resolve())
        items.append(rec)
    for side in root.glob("*.json"):
        if not side.is_file() or side.resolve() in claimed:
            continue
        recipe = read_sent_recipe(side)
        if recipe is None:
            continue
        items.append(
            {
                "id": side.stem,
                "name": side.name,
                "path": _posix(side),
                "mtime": side.stat().st_mtime,
                "recipe": recipe,
                "recipeMissing": False,
                "sidecar": _posix(side),
            }
        )
    items.sort(key=lambda row: (-row["mtime"], row["name"]))
    return items
