"""The brain's pin: one local model, fingerprinted before it is used.

``templeguard.model_pin`` holds the Ollama manifest digest and the sha256 that
Temple Guard **measured from the GGUF blob's bytes on disk**. Start refuses on a
mismatch, and a NULL pin means no brain (shown red).

The blob store is writable by any process running as the user, so the pin is only
worth anything if it is compared against bytes read back, never against a digest
the manifest merely declares. ``measure_blob`` re-hashes at most once per
``BLOB_CACHE_SECONDS`` per unchanged (size, mtime) pair, so a 5 s status poll does
not re-read a multi-gigabyte model.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


class PinError(RuntimeError):
    """The pin is NULL, malformed, or does not match the local model."""


_PIN_KEYS = {"manifest_digest", "gguf_sha256", "model"}

# A measurement is reused while the blob's size and mtime stay put, for this
# long. Anything older is re-hashed, so a swapped blob cannot hide behind a
# stale cache forever.
BLOB_CACHE_SECONDS = 300.0

# path -> (size, mtime_ns, measured_at_monotonic, sha256)
_MEASURED: dict[str, tuple[int, int, float, str]] = {}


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


def _sha256_file(path: Path) -> str:
    """Chunked sha256 of the file's bytes. Never loads the whole file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _cache_key(path: Path) -> str:
    try:
        return str(path.resolve()).lower()
    except OSError:
        return str(path).lower()


def measure_blob(path: Path, *, max_age: float = BLOB_CACHE_SECONDS) -> Optional[str]:
    """The sha256 measured from the blob's bytes, or None if it is not there.

    A cached measurement is reused only while both the size and the mtime are
    unchanged and it is younger than ``max_age`` seconds. Pass ``max_age=0`` to
    force a fresh read (a pin tap does this).
    """
    try:
        stat = path.stat()
    except OSError:
        _MEASURED.pop(_cache_key(path), None)
        return None
    key = _cache_key(path)
    cached = _MEASURED.get(key)
    now = time.monotonic()
    if cached and cached[0] == stat.st_size and cached[1] == stat.st_mtime_ns:
        if max_age > 0 and (now - cached[2]) <= max_age:
            return cached[3]
    try:
        measured = _sha256_file(path)
    except OSError:
        _MEASURED.pop(key, None)
        return None
    _MEASURED[key] = (stat.st_size, stat.st_mtime_ns, now, measured)
    return measured


@dataclass
class LocalModel:
    """What is actually on disk for one model name."""

    model: str
    manifest_digest: str
    gguf_sha256: Optional[str]  # measured from the blob's bytes
    gguf_declared: Optional[str]  # what the manifest declares; never trusted alone
    gguf_size: Optional[int]
    blob_present: bool
    blob_path: str = ""


def inspect_local_model(model: str, models_dir: Optional[Path] = None) -> LocalModel:
    """Read the local Ollama manifest and measure the GGUF blob it points at."""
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
    declared = None
    size = None
    for layer in layers:
        media = str(layer.get("mediaType") or "")
        if "model" in media:
            declared = str(layer.get("digest") or "").removeprefix("sha256:") or None
            size = layer.get("size")
            break
    models_dir = Path(models_dir) if models_dir else default_models_dir()
    blob = models_dir / "blobs" / f"sha256-{declared}" if declared else None
    measured = measure_blob(blob) if blob else None
    return LocalModel(
        model=model,
        manifest_digest=manifest_digest,
        gguf_sha256=measured,
        gguf_declared=declared,
        gguf_size=size if isinstance(size, int) else None,
        blob_present=bool(blob and blob.is_file()),
        blob_path=str(blob) if blob else "",
    )


def make_pin(model: str, *, models_dir: Optional[Path] = None) -> dict[str, Any]:
    """Build the pin the user would confirm. Never writes it; that is a tap.

    The pin holds the sha256 OF THE BLOB BYTES, so a later swap under the same
    name is caught. It refuses to pin a store that is already inconsistent.
    """
    local = inspect_local_model(model, models_dir)
    if not local.gguf_sha256:
        raise PinError(f"the GGUF blob for {model} is missing from the local model store")
    if local.gguf_declared != local.gguf_sha256:
        raise PinError(
            "the GGUF blob on disk does not match the digest its manifest declares; "
            "the model store is already changed, so no pin is offered"
        )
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


def verify(
    pin: Any,
    *,
    models_dir: Optional[Path] = None,
    max_cache_age: float = BLOB_CACHE_SECONDS,
) -> dict[str, Any]:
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
    if local.blob_path:
        # A fresh measurement, or a cached one only while size and mtime hold.
        local.gguf_sha256 = measure_blob(Path(local.blob_path), max_age=max_cache_age)
    reasons: list[str] = []
    if local.manifest_digest != pin["manifest_digest"]:
        reasons.append(
            "the manifest digest on disk is "
            f"{local.manifest_digest[:12]}… but the pin says {str(pin['manifest_digest'])[:12]}…"
        )
    if not local.blob_present:
        reasons.append("the GGUF blob is missing from the local model store")
    elif local.gguf_declared and local.gguf_sha256 and local.gguf_declared != local.gguf_sha256:
        reasons.append(
            "the GGUF blob on disk no longer matches the digest its own manifest declares "
            f"(declared {local.gguf_declared[:12]}…, measured {local.gguf_sha256[:12]}…)"
        )
    if (local.gguf_sha256 or "") != pin["gguf_sha256"]:
        reasons.append(
            "the GGUF sha256 measured from the blob on disk is "
            f"{str(local.gguf_sha256)[:12]}… but the pin says {str(pin['gguf_sha256'])[:12]}…"
        )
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
