"""Named settings for Temple Guard. NULL means off, and the screen names it.

Nothing here defaults an on state. ``templeguard.model_pin`` and
``templeguard.egress_allow`` stay NULL until the user sets them; the snapshot
reports NULL honestly instead of substituting a friendly default.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from plugins.temple_guard import constants as C

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SettingSpec:
    """One named setting, its NULL meaning, and how the panel shows it."""

    key: str
    label: str
    null_means: str
    meaning: str


SPECS: tuple[SettingSpec, ...] = (
    SettingSpec(
        C.SETTING_WATCH,
        "Watching",
        "Not watching",
        "NULL = not watching, shown red. On starts a watch cycle.",
    ),
    SettingSpec(
        C.SETTING_EGRESS,
        "Internet",
        "Off",
        "NULL = no internet. Ask me is a tap; there is no allow-all.",
    ),
    SettingSpec(
        C.SETTING_MODEL_PIN,
        "Model pin",
        "No brain loaded",
        "NULL = no brain, shown red. Start refuses on a pin mismatch.",
    ),
    SettingSpec(
        C.SETTING_SECOND_CHECK,
        "Second check",
        "Nothing runs",
        "NULL = nothing runs. The check must agree before any tap would run.",
    ),
    SettingSpec(
        C.SETTING_WATCHED_FOLDERS,
        "Watched folders",
        "None",
        "Empty = no folders watched. SHA-256 baseline of the folders you name.",
    ),
)

# Test seam: a config file path. None means the live Hermes config.
_config_path: Optional[Path] = None


def set_config_path(path: Optional[Path]) -> None:
    """Point reads/writes at a sandbox config (tests and the e2e harness)."""
    global _config_path
    _config_path = Path(path) if path else None
    _invalidate()


def _path() -> Path:
    if _config_path is not None:
        return _config_path
    from hermes_cli.config import get_config_path

    return Path(get_config_path())


_config_cache: Optional[dict[str, Any]] = None
_cache_stamp: Optional[float] = None


def _invalidate() -> None:
    global _config_cache, _cache_stamp
    _config_cache = None
    _cache_stamp = None


def _raw_section() -> dict[str, Any]:
    """The ``templeguard`` config section, read fresh when the file changes."""
    global _config_cache, _cache_stamp
    path = _path()
    try:
        stamp = path.stat().st_mtime
    except OSError:
        stamp = None
    if _config_cache is not None and stamp == _cache_stamp:
        return _config_cache
    data: dict[str, Any] = {}
    try:
        from hermes_yaml import safe_load  # Hermes ships ruamel, not PyYAML

        if path.is_file():
            parsed = safe_load(path.read_text(encoding="utf-8")) or {}
            section = parsed.get("templeguard")
            if isinstance(section, dict):
                data = section
    except Exception as exc:  # a broken config must not default the guard on
        logger.warning("temple_guard: config unreadable (%s); treating as NULL", exc)
        data = {}
    _config_cache = data
    _cache_stamp = stamp
    return data


def raw_section() -> dict[str, Any]:
    """The whole ``templeguard`` section as written (read-only copy)."""
    return dict(_raw_section())


def _value(key: str) -> Any:
    suffix = key.split(".", 1)[1]
    return _raw_section().get(suffix)


def setting_state(spec: SettingSpec) -> dict[str, Any]:
    value = _value(spec.key)
    is_null = value is None or value == "" or value == []
    if spec.key == C.SETTING_WATCHED_FOLDERS:
        is_null = not value
    return {
        "key": spec.key,
        "label": spec.label,
        "value": value,
        "null": bool(is_null),
        "shown": spec.null_means if is_null else _shown(spec.key, value),
        "meaning": spec.meaning,
    }


def _shown(key: str, value: Any) -> str:
    if key == C.SETTING_WATCH:
        return "On"
    if key == C.SETTING_EGRESS:
        return "Ask me · nothing sent"
    if key == C.SETTING_SECOND_CHECK:
        return "On"
    if key == C.SETTING_MODEL_PIN:
        if isinstance(value, dict):
            return str(value.get("short") or value.get("gguf_sha256") or "pinned")[:24]
        return str(value)
    if key == C.SETTING_WATCHED_FOLDERS:
        return f"{len(value)} folder(s)"
    return str(value)


def snapshot() -> dict[str, Any]:
    """Every named setting with its honest state, newest config read."""
    return {
        "settings": [setting_state(spec) for spec in SPECS],
        "watch_enabled": is_watching(),
        "egress": _value(C.SETTING_EGRESS),
        "second_check": is_second_check_on(),
        "model_pin": model_pin(),
        "watched_folders": watched_folders(),
        "root": root_dir(),
        "ollama_url": ollama_url(),
        "allowlist": allowlist(),
    }


def is_watching() -> bool:
    value = _value(C.SETTING_WATCH)
    return value is True


def is_second_check_on() -> bool:
    return _value(C.SETTING_SECOND_CHECK) is True


def model_pin() -> Optional[dict[str, Any]]:
    value = _value(C.SETTING_MODEL_PIN)
    return value if isinstance(value, dict) and value else None


def watched_folders() -> list[str]:
    value = _value(C.SETTING_WATCHED_FOLDERS)
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value] if isinstance(value, list) else []


def allowlist() -> list[str]:
    value = _raw_section().get("allowlist")
    return [str(v) for v in value] if isinstance(value, list) else []


def root_dir() -> Path:
    raw = _raw_section().get("root") or C.DEFAULT_ROOT
    return Path(str(raw))


def audit_dir() -> Path:
    return root_dir() / C.AUDIT_DIRNAME


def state_dir() -> Path:
    return root_dir() / C.STATE_DIRNAME


def ollama_url() -> str:
    raw = _raw_section().get("ollama_url") or C.DEFAULT_OLLAMA_URL
    return str(raw).rstrip("/")


def write(**values: Any) -> None:
    """Write ``templeguard.<name>`` keys in ONE config write.

    ``None`` removes the key, which is how a setting goes back to NULL. The
    only writable names are the five named settings plus the two operator
    choices (root, ollama_url); anything else raises before a write lands.
    """
    allowed = {
        "watch_enabled",
        "egress_allow",
        "model_pin",
        "second_check",
        "watched_folders",
        "root",
        "ollama_url",
        "allowlist",
    }
    updates: dict[str, Any] = {}
    for name, value in values.items():
        if name not in allowed:
            raise ValueError(f"temple_guard: {name} is not a named setting")
        updates[f"templeguard.{name}"] = value
    if not updates:
        return
    from hermes_cli.config_backend import write_config_keys

    write_config_keys(_path(), updates)
    _invalidate()
