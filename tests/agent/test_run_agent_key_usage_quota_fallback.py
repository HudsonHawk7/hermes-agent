"""A gateway key's usage-quota 400 falls back like Ollama's 429 session limit, or ends loud, never "malformed".

Measured (2026-11-30 20:48-20:50 CT): ForceRoute (OmniRoute, provider ``force-route``) answered a capped
key with HTTP 400 "This API key reached its daily usage quota (8%). Resets in 12m. ...". The loop read
it as a malformed request, aborted the turn and never tried ``fallback_providers``.

Drives the real ``run_conversation`` with the SDK client raising that exact error.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent.error_classifier import FailoverReason
from run_agent import AIAgent

QUOTA_400 = ("Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', 'message': "
             "'This API key reached its daily usage quota (8%). Resets in 12m. "
             "Choose another allowed model after reset.'}}")


def _tool_defs():
    return [{"type": "function", "function": {"name": "web_search", "description": "d",
                                               "parameters": {"type": "object", "properties": {}}}}]


@pytest.fixture()
def agent():
    with (
        patch("model_tools.get_tool_definitions", return_value=_tool_defs()),
        patch("model_tools.check_toolset_requirements", return_value={}),
        patch("agent.process_bootstrap.OpenAI"),
    ):
        a = AIAgent(api_key="test-key-1234567890", base_url="http://127.0.0.1:20128/v1",
                    quiet_mode=True, skip_context_files=True, skip_memory=True)
    a.client = MagicMock()
    a._cached_system_prompt = "You are helpful."
    a._use_prompt_caching = False
    a.compression_enabled = False
    a.save_trajectories = False
    a.api_mode = "chat_completions"
    a.provider = "custom:force-route"
    a.model = "claude-sonnet-5-5"
    return a


def _quota_error() -> Exception:
    exc = Exception(QUOTA_400)
    exc.status_code = 400
    exc.body = {"type": "error", "error": {"type": "invalid_request_error", "message": QUOTA_400}}
    return exc


def _ok(text: str):
    msg = SimpleNamespace(content=text, tool_calls=None, reasoning=None, reasoning_content=None,
                          reasoning_details=None, role="assistant")
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                           model="fallback/model", usage=None)


def _run(agent, **extra_patches):
    with (
        patch.object(agent, "_persist_session"),
        patch.object(agent, "_save_trajectory"),
        patch.object(agent, "_cleanup_task_resources"),
    ):
        return agent.run_conversation("hello")


def test_c_with_fallback_providers_the_quota_wall_falls_back(agent):
    agent._fallback_chain = [{"provider": "openrouter", "model": "anthropic/claude-sonnet-4"}]
    agent._fallback_index = 0
    agent.client.chat.completions.create.side_effect = [_quota_error(), _ok("Recovered on fallback")]

    seen = {}

    def _activate(reason=None, **kw):
        seen.update(kw)
        agent._fallback_index = len(agent._fallback_chain)
        return True

    with patch.object(agent, "_try_activate_fallback", side_effect=_activate) as activate:
        result = _run(agent)

    activate.assert_called_once()
    assert activate.call_args.kwargs["reason"] == FailoverReason.billing
    assert seen["reset_at"] > 0  # the wall's reset time travels with the fallback, "Resets in 12m"
    assert result["completed"] is True
    assert result["final_response"] == "Recovered on fallback"
    assert agent.client.chat.completions.create.call_count == 2


def test_c_with_no_fallback_the_turn_ends_as_a_billing_wall_not_malformed(agent):
    agent._fallback_chain = []
    agent._fallback_index = 0
    agent.client.chat.completions.create.side_effect = [_quota_error()]

    result = _run(agent)

    assert result["completed"] is False
    text = (result.get("final_response") or "") + " " + str(result.get("error") or "")
    assert "malformed" not in text.lower(), text
    assert "quota" in text.lower() or "billing" in text.lower() or "credits" in text.lower(), text
    assert agent.client.chat.completions.create.call_count == 1  # not retried in place against the wall


def test_d_with_no_fallback_the_billing_wall_names_the_reset_moment(agent):
    """The wall's own "Resets in 12m" reaches ``failure_resets_at`` and the text a card quotes.

    Measured 2026-12-02 (probe review, PR 113): the turn ended ``billing``, but
    ``failure_resets_at`` was None and the card's 300-char detail held no reset moment, because
    the billing branch returns its result before the shared limit stamp runs. A card blocked on a
    capped key must say when the key works again — that is the whole point of blocking loud.
    """
    import time

    from agent.turn_failure_copy import limit_reset_copy

    agent._fallback_chain = []
    agent._fallback_index = 0
    agent.client.chat.completions.create.side_effect = [_quota_error()]

    before = time.time()
    result = _run(agent)
    after = time.time()

    assert result["completed"] is False
    assert result["failure_reason"] == "billing"
    resets_at = result.get("failure_resets_at")
    assert resets_at is not None, result.get("final_response")
    # "Resets in 12m" -> a moment ~12 minutes out, never the text alone or a past moment.
    assert before + 11.5 * 60 <= resets_at <= after + 12.5 * 60
    # The card quotes the tail of final_response ([-300:]) — the moment must be in it.
    tail = result["final_response"][-300:]
    assert "resets at" in tail.lower(), tail
    assert limit_reset_copy(resets_at) in tail
