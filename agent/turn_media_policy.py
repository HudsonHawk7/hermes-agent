"""This-turn-only media: earlier turns' pictures and videos never go back to the model.

One shared policy for every surface (1:1 chat, calls, group rooms, CLI/TUI, API server):
``build_api_messages`` runs it on the per-call wire copy after the DB image replay, so stored
history and what the user sees are never touched. A call sends one camera frame per turn;
replaying old frames would make the model read 10, 20, 50 images per reply. Each stripped image or
video becomes a short text stand-in such as ``[picture the user sent at 18:42]``. Rows this turn
appended (its own user message, tool results, screenshots) are never stripped.

Setting: ``vision.media_past_turns`` = how many earlier user turns keep their media. Unset/null
means 0: only this turn's media is sent. A value that is not a non-negative integer logs a warning
and behaves as 0. Rewriting an earlier row once, when its turn ages out, is the accepted price on the
prompt cache.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

_IMAGE_TYPES = frozenset({"image_url", "input_image", "image"})
_VIDEO_TYPES = frozenset({"video_url", "input_video", "video"})
_MEDIA_TYPES = _IMAGE_TYPES | _VIDEO_TYPES
_WHO = {"user": "the user sent", "assistant": "you sent", "tool": "a tool returned"}


def resolve_media_past_turns(cfg: Optional[dict]) -> int:
    """``vision.media_past_turns`` as an int >= 0. Unset/null = 0 (this turn only)."""
    vision = (cfg or {}).get("vision")
    raw = (vision if isinstance(vision, dict) else {}).get("media_past_turns")
    if raw is None:
        return 0
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    logger.warning("vision.media_past_turns=%r is not a non-negative integer (null = this turn only); "
                   "sending this turn's media only", raw)
    return 0


def _stand_in(part_type: str, role: str, ts: Any) -> str:
    kind = "video" if part_type in _VIDEO_TYPES else "picture"
    who = _WHO.get(role, "was sent")
    if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
        return f"[{kind} {who} at {time.strftime('%H:%M', time.localtime(ts))}]"
    return f"[earlier {kind} {who}]"


def _is_media(part: Any) -> bool:
    return isinstance(part, dict) and part.get("type") in _MEDIA_TYPES


def _part_text(parts: Any) -> str:
    """The text of a part list, joined — used when an envelope carries no ``text_summary``."""
    if not isinstance(parts, list):
        return ""
    return " ".join(str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("type") == "text").strip()


def _strip_content(content: Any, role: str, ts: Any) -> tuple[Any, int]:
    """``(new_content, media_count)``; the same object back when it carries no media."""
    if isinstance(content, dict) and content.get("_multimodal"):
        # Native multimodal tool-result envelope: collapse to its text, keeping whatever text the
        # tool also produced (text_summary first, else the envelope's own text parts).
        parts = content.get("content")
        media = [p for p in parts if _is_media(p)] if isinstance(parts, list) else []
        if not media:
            return content, 0
        summary = str(content.get("text_summary") or _part_text(parts))[:200]
        return _stand_in(media[0]["type"], role, ts) + (f" {summary}" if summary else ""), len(media)
    if not isinstance(content, list) or not any(_is_media(p) for p in content):
        return content, 0
    out = [{"type": "text", "text": _stand_in(p["type"], role, ts)} if _is_media(p) else p for p in content]
    return out, sum(1 for p in content if _is_media(p))


def _strip_legacy_blocks(msg: dict[str, Any]) -> int:
    """Drop image/video blocks from the legacy ``_anthropic_content_blocks`` stash (old rows only).

    ``anthropic_message_convert`` re-emits those blocks as tool_result image blocks after the
    wire copy is built, so leaving them alone would put an older turn's picture back on the wire.
    """
    blocks = msg.get("_anthropic_content_blocks")
    if not isinstance(blocks, list):
        return 0
    media = [b for b in blocks if isinstance(b, dict) and str(b.get("type") or "") in ("image", "video")]
    if not media:
        return 0
    msg["_anthropic_content_blocks"] = [b for b in blocks if not (isinstance(b, dict) and str(b.get("type") or "") in ("image", "video"))]
    return len(media)


def _has_media(msg: Any) -> bool:
    if not isinstance(msg, dict):
        return False
    content = msg.get("content")
    if isinstance(content, dict) and content.get("_multimodal"):
        return any(_is_media(p) for p in content.get("content") or [])
    if isinstance(content, list) and any(_is_media(p) for p in content):
        return True
    blocks = msg.get("_anthropic_content_blocks")
    return isinstance(blocks, list) and any(
        isinstance(b, dict) and str(b.get("type") or "") in ("image", "video") for b in blocks)


def _media_signature(msg: dict[str, Any]) -> Optional[tuple[str, str]]:
    """Identify a wire row by role + content bytes, so a clone of it is recognisable later.

    The legacy ``_anthropic_content_blocks`` stash is part of the signature: it is media too, and
    a signature over ``content`` alone would let an older stashed picture match a text-identical
    current row.
    """
    try:
        blob = json.dumps({"content": msg.get("content"),
                           "blocks": msg.get("_anthropic_content_blocks")}, sort_keys=True, default=str)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return None
    return str(msg.get("role") or ""), hashlib.sha256(blob.encode("utf-8", "replace")).hexdigest()


def media_window_start(api_messages: list[dict[str, Any]], split: int, keep_turns: int) -> int:
    """Index before which media is stripped: ``split`` (this turn's user row) when ``keep_turns`` is 0,
    else the start of the ``keep_turns``-th newest earlier user turn."""
    split = max(0, min(split, len(api_messages)))
    if keep_turns <= 0:
        return split
    users = [i for i in range(split) if isinstance(api_messages[i], dict) and api_messages[i].get("role") == "user"]
    return users[-keep_turns] if len(users) >= keep_turns else 0


def strip_past_turn_media(api_messages: list[dict[str, Any]], timestamps: list[Any],
                          split: int, keep_turns: int) -> int:
    """Replace media on wire rows before the window with text stand-ins, in place.

    ``timestamps[i]`` is the source row's ``timestamp`` (the wire copy has dropped it), aligned
    index-for-index with ``api_messages`` (no system row yet). Returns the number replaced."""
    stripped = 0
    for i in range(media_window_start(api_messages, split, keep_turns)):
        msg = api_messages[i]
        if not isinstance(msg, dict):
            continue
        ts = timestamps[i] if i < len(timestamps) else None
        new, n = _strip_content(msg.get("content"), str(msg.get("role") or ""), ts)
        if n:
            msg["content"] = new
            stripped += n
        stripped += _strip_legacy_blocks(msg)
    return stripped


def _turn_media_window(agent: Any) -> int:
    """``vision.media_past_turns`` for this turn, resolved once per turn (frozen admission clock),
    so every tool-loop request of one turn sends the same bytes."""
    key = getattr(agent, "_current_turn_timestamp", None)
    cached = getattr(agent, "_turn_media_window", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    from hermes_cli.config import load_config_readonly

    keep = resolve_media_past_turns(load_config_readonly())
    agent._turn_media_window = (key, keep)
    return keep


def _allowed_signatures(api_messages: list[dict[str, Any]]) -> frozenset:
    """Signatures of the wire rows that are allowed to carry media (this turn's + the window's)."""
    out = set()
    for msg in api_messages:
        if _has_media(msg):
            sig = _media_signature(msg)
            if sig is not None:
                out.add(sig)
    return frozenset(out)


def remember_allowed_media(agent: Any, api_messages: list[dict[str, Any]]) -> None:
    """Extend the remembered allowlist (ephemeral prefill rows are current context, not history)."""
    allowed = set(getattr(agent, "_turn_media_allowed", frozenset()) or frozenset())
    allowed |= _allowed_signatures(api_messages)
    agent._turn_media_allowed = frozenset(allowed)


def strip_for_agent(agent: Any, api_messages: list[dict[str, Any]], source_messages: list[dict[str, Any]],
                    split: int) -> None:
    """``build_api_messages`` hook: earlier turns' media leaves the wire copy."""
    timestamps = [m.get("timestamp") if isinstance(m, dict) else None for m in source_messages]
    if n := strip_past_turn_media(api_messages, timestamps, split, _turn_media_window(agent)):
        logger.info("turn_media: %d earlier image(s)/video(s) went as text stand-ins", n)
    # Remember which rows may keep media, so a later per-request hook that hands back a fresh
    # clone of canonical history can be held to the same rule (see enforce_after_replacement_hook).
    agent._turn_media_allowed = _allowed_signatures(api_messages)


def _last_user_row(api_messages: list[dict[str, Any]]) -> int:
    for i in range(len(api_messages) - 1, -1, -1):
        msg = api_messages[i]
        if isinstance(msg, dict) and msg.get("role") == "user":
            return i
    return len(api_messages)


def enforce_after_replacement_hook(agent: Any, api_messages: list[dict[str, Any]]) -> int:
    """Re-apply the policy after a hook that may replace the request with clones of history.

    A context engine's ``select_context()`` runs after ``build_api_messages`` and may hand back
    copies of earlier canonical rows, which would put their media back on the wire. Rows the build
    step already cleared stay clean; anything else is stripped here. Without a remembered allowlist
    (a caller that skipped the build step) only the last user turn's media is kept.
    """
    allowed = getattr(agent, "_turn_media_allowed", None)
    if allowed is None:
        anchor = _last_user_row(api_messages)
        allowed = _allowed_signatures(api_messages[anchor:])
    else:
        # Consume it: a request built without the build step must not be judged against the
        # previous turn's list, whose rows are old rows by then.
        agent._turn_media_allowed = None
    stripped = 0
    for msg in api_messages:
        if not isinstance(msg, dict) or not _has_media(msg):
            continue
        if _media_signature(msg) in allowed:
            continue
        new, n = _strip_content(msg.get("content"), str(msg.get("role") or ""), msg.get("timestamp"))
        if n:
            msg["content"] = new
            stripped += n
        stripped += _strip_legacy_blocks(msg)
    if stripped:
        logger.info("turn_media: stripped %d image(s)/video(s) a request hook put back", stripped)
    return stripped
