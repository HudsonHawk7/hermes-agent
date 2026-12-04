"""Bounded fast-mode windows (``/fast auto`` and ``/fast cold``).

``agent.service_tier``: ``None`` (normal), ``"priority"`` / ``"ultrafast"`` (static tiers,
pinned into ``agent.request_overrides`` at build time), ``"auto"`` (every user turn opens a
window of ``agent.fast_auto_seconds``) or ``"cold"`` (only a session's first turn,
no prior history, opens it). The provider's fast override is layered onto request
kwargs only while the window is open; only per-request params (``service_tier`` /
``speed``) vary, so the request body stays byte-identical. Anthropic keeps a separate
prompt cache per speed, so each Anthropic window boundary re-writes the prefix at the
new speed.
"""

from __future__ import annotations

import time
from typing import Any

BOUNDED_MODES = frozenset({"auto", "cold"})
DEFAULT_WINDOW_SECONDS = 60
# Documented fast-mode rate-limit headers; a limit of 0 means the organization has no fast
# capacity for the model (https://platform.claude.com/docs/en/build-with-claude/fast-mode).
_FAST_LIMIT_HEADERS = ("anthropic-fast-input-tokens-limit", "anthropic-fast-output-tokens-limit")
#: Tiers sent on every request of the session (OpenAI ``service_tier`` values; ``priority`` also
#: selects Anthropic/xAI fast mode). Ultrafast is OpenAI-only and gated per model.
STATIC_TIERS = frozenset({"priority", "ultrafast"})
# Codex app-server names for wire tiers it accepts (turn/start.serviceTier); a tier missing here is not sent.
CODEX_TIER_WORDS: dict[str, str] = {"priority": "fast"}
NORMAL_TIER_WORDS = frozenset({"", "normal", "default", "standard", "off", "none"})
# User/config word -> agent.service_tier. The single table every surface (config loaders, /fast
# on CLI / gateway / TUI) parses through, so a new tier is one edit.
SERVICE_TIER_WORDS: dict[str, str] = {
    "fast": "priority", "priority": "priority", "on": "priority",
    "ultrafast": "ultrafast", "ultra": "ultrafast", "auto": "auto", "cold": "cold",
}
# Typed /fast shorthands -> canonical /fast word (pickers always send the canonical value).
FAST_ARG_ALIASES: dict[str, str] = {"ultra": "ultrafast"}


def parse_service_tier(raw: Any) -> str | None:
    """``agent.service_tier`` for a user/config word; None for normal and for unknown words."""
    value = str(raw or "").strip().lower()
    return None if value in NORMAL_TIER_WORDS else SERVICE_TIER_WORDS.get(value)


def parse_exact_service_tier(raw: Any) -> str:
    """Strict :func:`parse_service_tier` for an explicit client pick: ``""`` pins normal, an unknown
    word raises ``ValueError`` instead of silently reading as normal."""
    value = str(raw or "").strip().lower()
    if value not in NORMAL_TIER_WORDS and value not in SERVICE_TIER_WORDS:
        raise ValueError(f"unknown service tier: {value}")
    return parse_service_tier(value) or ""


def service_tier_word(tier: Any) -> str:
    """The user-facing word for a stored tier (``priority`` -> ``fast``, None/"" -> ``normal``)."""
    return {"priority": "fast", None: "normal", "": "normal"}.get(tier, tier)


def begin_turn(agent: Any, conversation_history: Any) -> None:
    """Open (or refuse) the fast window at a user-turn boundary."""
    mode = getattr(agent, "service_tier", None)
    agent._fast_until = 0.0
    if mode not in BOUNDED_MODES:
        return
    if mode == "cold" and any(
        isinstance(m, dict) and m.get("role") in ("user", "assistant", "tool")
        for m in (conversation_history or ())
    ):
        return
    try:
        window = float(getattr(agent, "fast_auto_seconds", DEFAULT_WINDOW_SECONDS))
    except (TypeError, ValueError):
        window = DEFAULT_WINDOW_SECONDS
    agent._fast_until = time.monotonic() + max(window, 0.0)


def effective_request_overrides(agent: Any) -> dict[str, Any]:
    """``agent.request_overrides`` plus the fast override while the window is open, minus
    ``speed`` for a model this session learned has no fast capacity."""
    overrides = dict(getattr(agent, "request_overrides", None) or {})
    if getattr(agent, "service_tier", None) in BOUNDED_MODES and time.monotonic() < getattr(agent, "_fast_until", 0.0):
        from hermes_cli.models import resolve_fast_mode_overrides
        base_url = getattr(agent, "base_url", None)
        if getattr(agent, "api_mode", None) == "anthropic_messages":
            base_url = getattr(agent, "_anthropic_base_url", None) or base_url
        overrides.update(
            resolve_fast_mode_overrides(getattr(agent, "model", None), provider=getattr(agent, "provider", None), base_url=base_url) or {}
        )
    if fast_mode_marked_unavailable(agent):
        overrides.pop("speed", None)
        if overrides.get("service_tier") in STATIC_TIERS:
            overrides.pop("service_tier", None)
    from agent.codex_service_tiers import apply_daybreak, negotiate_request_tier
    negotiate_request_tier(agent, overrides)
    apply_daybreak(agent, overrides)
    return overrides


# Words in a fast-mode 429 that mean the account has no fast access at all (no limit headers sent),
# e.g. "Usage credits are required for fast mode."
_NO_FAST_WORDS = ("credit", "not available", "not enabled", "unavailable", "no access", "not have access")
#: The one line the user sees when a fast request is refused and retried at normal speed.
FAST_UNAVAILABLE_NOTICE = "Fast mode is not available on this account; answered at normal speed."
#: Status kind of that line, so surfaces can refresh the fast pill when it fires.
FAST_STATUS_KIND = "fast_mode"


def _request_was_fast(api_kwargs: dict) -> bool:
    if api_kwargs.get("speed") == "fast" or (api_kwargs.get("extra_body") or {}).get("speed") == "fast":
        return True
    return api_kwargs.get("service_tier") in STATIC_TIERS


def _error_text(api_error: Any) -> str:
    parts = []
    for attr in ("body", "message"):
        try:
            value = getattr(api_error, attr, None)
        except Exception:  # health: allow BLE001 -- a broken error attribute is just no text
            value = None
        if value:
            parts.append(str(value))
    parts.append(str(api_error))
    return " ".join(parts).lower()


def fast_mode_unprovisioned(api_error: Any, api_kwargs: Any) -> bool:
    """True for a 429 on a fast request the account cannot serve fast: a fast-mode limit header
    of 0, or a refusal that names fast mode itself ("Usage credits are required for fast mode").
    Waiting, rotating keys or falling back cannot fix it; the same model at normal speed can."""
    if getattr(api_error, "status_code", None) != 429 or not isinstance(api_kwargs, dict):
        return False
    if not _request_was_fast(api_kwargs):
        return False
    headers = getattr(getattr(api_error, "response", None), "headers", None)
    limits = [str(headers.get(name, "")).strip() for name in _FAST_LIMIT_HEADERS] if headers is not None else []
    if "0" in limits:
        return True
    if any(limit.isdigit() for limit in limits):
        return False  # a real fast limit that ran out is transient: the retry-after path owns it
    text = _error_text(api_error)
    return "fast mode" in text and any(word in text for word in _NO_FAST_WORDS)


def fast_mode_marked_unavailable(agent: Any) -> bool:
    """True when this session learned the agent's current model has no fast capacity."""
    return getattr(agent, "model", None) in (getattr(agent, "_fast_mode_unavailable_models", None) or ())


def rescope_fast_overrides(agent: Any) -> None:
    """Re-derive the pinned fast keys for the route the agent is on NOW. Called on every fallback,
    restore and model switch: the previous model's ``speed`` / ``service_tier`` must never ride
    into a provider that does not take it (an OpenAI-wire client raises TypeError on ``speed``).
    Capability comes only from ``resolve_fast_mode_overrides``; a model without fast gets none."""
    overrides = dict(getattr(agent, "request_overrides", None) or {})
    overrides.pop("speed", None)
    if overrides.get("service_tier") in STATIC_TIERS:  # a caller's own non-fast tier (e.g. flex) is not ours to drop
        overrides.pop("service_tier", None)
    tier = getattr(agent, "service_tier", None)
    if tier in STATIC_TIERS:
        from hermes_cli.models import resolve_fast_mode_overrides
        base_url = getattr(agent, "base_url", None)
        if getattr(agent, "api_mode", None) == "anthropic_messages":
            base_url = getattr(agent, "_anthropic_base_url", None) or base_url
        try:
            fast = resolve_fast_mode_overrides(
                getattr(agent, "model", None), provider=getattr(agent, "provider", None), base_url=base_url,
                tier="ultrafast" if tier == "ultrafast" else None)
        except Exception:  # health: allow BLE001 -- unknown capability means no fast key, never a stale one
            fast = None
        overrides.update(fast or {})
    agent.request_overrides = overrides


def mark_fast_mode_unavailable(agent: Any) -> bool:
    """Stop sending ``speed`` for the current model for the rest of the session. False when the
    model was already marked, so the caller retries at most once per model."""
    model = getattr(agent, "model", None)
    unavailable = getattr(agent, "_fast_mode_unavailable_models", None)
    if not isinstance(unavailable, set):
        unavailable = agent._fast_mode_unavailable_models = set()
    if not model or model in unavailable:
        return False
    unavailable.add(model)
    return True
