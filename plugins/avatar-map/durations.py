"""Clip length by what the clip does. Settings only. No hidden default.

avatar_map.durations names the seconds for base, spark, closer, bridge, and garment.
A clothing change (take-off-*, drape, take off, put on) uses garment even when the
plan kind is bridge. A missing or out-of-range key is a SettingsError that names it.
"""
import re

from .force_media_core.settings import SettingsError, require
from .force_media_core.video_loras import H3_MAX_S, H3_MIN_S

DURATION_KEYS = ("base", "spark", "closer", "bridge", "garment")
_TAKE_OFF_ID = re.compile(r"(?:^|[^a-z0-9])take-off-", re.IGNORECASE)
_CLOTHING_WORDS = re.compile(
    r"\b(?:drape|take[\s-]+off|taking off|put[\s-]+on|putting on|takes off|puts on)\b",
    re.IGNORECASE,
)


def is_garment(segment_id, words=""):
    """True when the id or the command words name taking off or putting on clothing."""
    ident = segment_id if isinstance(segment_id, str) else ""
    spoken = words if isinstance(words, str) else ""
    if _TAKE_OFF_ID.search(ident):
        return True
    haystack = f"{ident.replace('-', ' ')} {spoken}"
    return _CLOTHING_WORDS.search(haystack) is not None


def duration_key(kind, segment_id="", words=""):
    """The settings key for this clip. Garment wins over the plan kind."""
    if is_garment(segment_id, words):
        return "garment"
    if kind in DURATION_KEYS and kind != "garment":
        return kind
    return None


def seconds_for(cfg, kind, segment_id="", words=""):
    """The setting for this clip. A missing key is named. Never a code default."""
    key = duration_key(kind, segment_id, words)
    if key is None:
        named = kind if isinstance(kind, str) else ""
        raise SettingsError(f"avatar_map.durations has no length for kind {named!r}")
    return require(
        cfg, f"avatar_map.durations.{key}", (int,),
        rule=lambda value: H3_MIN_S <= value <= H3_MAX_S)
