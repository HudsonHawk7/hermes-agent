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


def _strip_content(content: Any, role: str, ts: Any) -> tuple[Any, int]:
    """``(new_content, media_count)``; the same object back when it carries no media."""
    if isinstance(content, dict) and content.get("_multimodal"):
        # Native multimodal tool-result envelope: collapse to its text summary.
        parts = content.get("content")
        media = [p for p in parts if _is_media(p)] if isinstance(parts, list) else []
        if not media:
            return content, 0
        summary = str(content.get("text_summary") or "")[:200]
        return _stand_in(media[0]["type"], role, ts) + (f" {summary}" if summary else ""), len(media)
    if not isinstance(content, list) or not any(_is_media(p) for p in content):
        return content, 0
    out = [{"type": "text", "text": _stand_in(p["type"], role, ts)} if _is_media(p) else p for p in content]
    return out, sum(1 for p in content if _is_media(p))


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


def strip_for_agent(agent: Any, api_messages: list[dict[str, Any]], source_messages: list[dict[str, Any]],
                    split: int) -> None:
    """``build_api_messages`` hook: earlier turns' media leaves the wire copy."""
    if split <= 0 or not any(isinstance(m, dict) and isinstance(m.get("content"), (list, dict))
                             for m in api_messages[:split]):
        return
    timestamps = [m.get("timestamp") if isinstance(m, dict) else None for m in source_messages]
    if n := strip_past_turn_media(api_messages, timestamps, split, _turn_media_window(agent)):
        logger.info("turn_media: sent this turn's media only; %d earlier image(s)/video(s) as text", n)
