"""A backup that is skipped because it is out of credits must be SAID, not only logged.

Field repro (12/1): every builder seat's only backup was out of credits; the skip went to agent.log
("Fallback skip: ... credential pool is exhausted") and the chat showed nothing, so the user could not
tell a dead backup from a slow one. Contract: the skip reaches the user's status rail naming the
skipped provider, and when no backup is left the user is told so plainly.

Drives the real ``try_activate_fallback`` with stand-in credential pools (the pool is the seam the
skip reads: ``has_available`` / ``next_available_at``).
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def _pool(provider: str, *, benched_for: float | None):
    pool = MagicMock()
    pool.provider = provider
    pool.has_credentials.return_value = True
    pool.has_available.return_value = benched_for is None
    pool.next_available_at.return_value = None if benched_for is None else time.time() + benched_for
    return pool


def _agent(chain):
    agent = MagicMock()
    agent.provider, agent.model = "anthropic", "claude"
    agent.base_url, agent.api_mode, agent.api_key = "https://api.anthropic.com", "chat_completions", "k"
    agent._fallback_activated = False
    agent._fallback_index = 0
    agent._fallback_chain = chain
    agent._unavailable_fallback_keys = None
    agent._rate_limited_until = 0
    agent._turn_display_kind = None
    agent._credential_pool = _pool("anthropic", benched_for=None)
    agent._is_azure_openai_url.return_value = False
    agent._is_direct_openai_url.return_value = False
    agent._provider_model_requires_responses_api.return_value = False
    agent._anthropic_prompt_cache_policy.return_value = (False, False)
    agent.context_compressor = None
    return agent


def _shown(agent) -> list[str]:
    """Every line that reached the user's status rail (any kind) during the call."""
    lines = []
    for call in agent._emit_status_kind.call_args_list + agent._emit_diagnostic_status.call_args_list:
        lines.extend(str(a) for a in call.args)
    return lines


def test_an_out_of_credits_backup_is_skipped_and_the_user_is_told():
    from agent.chat_completion_helpers import try_activate_fallback

    agent = _agent([{"provider": "openai-codex", "model": "gpt-5.5"}, {"provider": "openrouter", "model": "m"}])
    pools = {"openai-codex": _pool("openai-codex", benched_for=30995), "openrouter": _pool("openrouter", benched_for=None)}
    client = SimpleNamespace(api_key="k", base_url="https://openrouter.ai/api/v1", _custom_headers={})

    with patch("agent.auxiliary_client.resolve_provider_client", return_value=(client, "m")), \
            patch("agent.credential_pool.load_pool", side_effect=lambda p: pools[p]):
        assert try_activate_fallback(agent) is True

    assert agent.provider == "openrouter"  # the healthy backup still serves
    skipped = [line for line in _shown(agent) if "openai-codex" in line]
    assert skipped, f"the out-of-credits backup was skipped silently; the user saw only {_shown(agent)!r}"


def test_when_every_backup_is_out_the_user_is_told_nothing_is_left():
    from agent.chat_completion_helpers import try_activate_fallback

    agent = _agent([{"provider": "openai-codex", "model": "gpt-5.5"}])
    pools = {"openai-codex": _pool("openai-codex", benched_for=30995)}

    with patch("agent.auxiliary_client.resolve_provider_client") as resolve, \
            patch("agent.credential_pool.load_pool", side_effect=lambda p: pools[p]):
        assert try_activate_fallback(agent) is False

    resolve.assert_not_called()  # no client was built for a benched backup
    shown = _shown(agent)
    assert any("openai-codex" in line for line in shown), f"nothing told the user why no backup ran: {shown!r}"
