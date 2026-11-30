"""The brain's pin: one local model, fingerprinted before it is used.

``templeguard.model_pin`` holds the Ollama manifest digest and the GGUF sha256.
Start refuses on a mismatch, and a NULL pin means no brain (shown red).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


class PinError(RuntimeError):
    """The pin is NULL, malformed, or does not match the local model."""


_PIN_KEYS = {"manifest_digest", "gguf_sha256", "model"}


def default_models_dir() -> Path:
    """Ollama's local model store (never a network path)."""
    import os

    if os.environ.get("OLLAMA_MODELS"):
        return Path(os.environ["OLLAMA_MODELS"])
    return Path.home() / ".ollama" / "models"


def manifest_path(model: str, models_dir: Optional[Path] = None) -> Path:
    """``~/.ollama/models/manifests/<host>/<namespace>/<name>/<tag>``."""
    models_dir = Path(models_dir) if models_dir else default_models_dir()
    name, _, tag = model.partition(":")
    tag = tag or "latest"
    root = models_dir / "manifests"
    for host in ("registry.ollama.ai", "index.docker.io", "localhost"):
        candidate = root / host / "library" / name / tag
        if candidate.is_file():
            return candidate
    return root / "registry.ollama.ai" / "library" / name / tag


def _sha256_file(path: Path, *, limit: int = 512 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    read = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            read += len(chunk)
            if read > limit:
                raise PinError(f"{path.name} is larger than the {limit} byte hash limit")
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class LocalModel:
    """What is actually on disk for one model name."""

    model: str
    manifest_digest: str
    gguf_sha256: Optional[str]
    gguf_size: Optional[int]
    blob_present: bool


def inspect_local_model(model: str, models_dir: Optional[Path] = None) -> LocalModel:
    """Read the local Ollama manifest: its own digest plus the GGUF layer digest."""
    path = manifest_path(model, models_dir)
    if not path.is_file():
        raise PinError(f"no local Ollama manifest for {model} (looked at {path})")
    raw = path.read_bytes()
    manifest_digest = hashlib.sha256(raw).hexdigest()
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PinError(f"the manifest for {model} is not readable JSON") from exc
    layers = doc.get("layers") or []
    gguf = None
    size = None
    for layer in layers:
        media = str(layer.get("mediaType") or "")
        if "model" in media:
            gguf = str(layer.get("digest") or "").removeprefix("sha256:")
            size = layer.get("size")
            break
    models_dir = Path(models_dir) if models_dir else default_models_dir()
    blob = models_dir / "blobs" / f"sha256-{gguf}" if gguf else None
    return LocalModel(
        model=model,
        manifest_digest=manifest_digest,
        gguf_sha256=gguf,
        gguf_size=size if isinstance(size, int) else None,
        blob_present=bool(blob and blob.is_file()),
    )


def make_pin(model: str, *, models_dir: Optional[Path] = None) -> dict[str, Any]:
    """Build the pin the user would confirm. Never writes it; that is a tap."""
    local = inspect_local_model(model, models_dir)
    if not local.gguf_sha256:
        raise PinError(f"the manifest for {model} has no model (GGUF) layer")
    return {
        "model": model,
        "manifest_digest": local.manifest_digest,
        "gguf_sha256": local.gguf_sha256,
        "gguf_size": local.gguf_size,
        "short": f"{local.gguf_sha256[:4]}…{local.gguf_sha256[-4:]}",
    }


def validate_shape(pin: Any) -> dict[str, Any]:
    if not isinstance(pin, dict):
        raise PinError("templeguard.model_pin is not a pin")
    missing = _PIN_KEYS - set(pin)
    if missing:
        raise PinError("templeguard.model_pin is missing " + ", ".join(sorted(missing)))
    for key in _PIN_KEYS:
        if not isinstance(pin.get(key), str) or not pin.get(key):
            raise PinError(f"templeguard.model_pin.{key} must be a non-empty string")
    if not re.fullmatch(r"[0-9a-f]{64}", str(pin["manifest_digest"])):
        raise PinError("templeguard.model_pin.manifest_digest must be a sha256 hex digest")
    if not re.fullmatch(r"[0-9a-f]{64}", str(pin["gguf_sha256"])):
        raise PinError("templeguard.model_pin.gguf_sha256 must be a sha256 hex digest")
    return pin


def verify(pin: Any, *, models_dir: Optional[Path] = None) -> dict[str, Any]:
    """Check the pin against the model on disk. Start refuses on any mismatch."""
    if pin in (None, {}, ""):
        return {
            "ok": False,
            "reasons": ["templeguard.model_pin is NULL: no brain is loaded"],
            "pin": None,
        }
    try:
        pin = validate_shape(pin)
    except PinError as exc:
        return {"ok": False, "reasons": [str(exc)], "pin": None}
    try:
        local = inspect_local_model(str(pin["model"]), models_dir)
    except PinError as exc:
        return {"ok": False, "reasons": [str(exc)], "pin": pin}
    reasons: list[str] = []
    if local.manifest_digest != pin["manifest_digest"]:
        reasons.append(
            "the manifest digest on disk is "
            f"{local.manifest_digest[:12]}… but the pin says {str(pin['manifest_digest'])[:12]}…"
        )
    if (local.gguf_sha256 or "") != pin["gguf_sha256"]:
        reasons.append(
            "the GGUF sha256 on disk is "
            f"{str(local.gguf_sha256)[:12]}… but the pin says {str(pin['gguf_sha256'])[:12]}…"
        )
    if not local.blob_present:
        reasons.append("the GGUF blob is missing from the local model store")
    return {"ok": not reasons, "reasons": reasons, "pin": pin, "local": local.__dict__}


def fingerprint(pin: Optional[dict[str, Any]]) -> dict[str, str]:
    """What the panel shows: short and full. A NULL pin shows NULL, never a sample."""
    if not pin or not isinstance(pin, dict) or not pin.get("gguf_sha256"):
        return {"state": "null", "short": "NULL", "full": "NULL", "model": ""}
    full = str(pin["gguf_sha256"])
    return {
        "state": "pinned",
        "short": f"{full[:4]}…{full[-4:]}",
        "full": full,
        "model": str(pin.get("model") or ""),
    }
