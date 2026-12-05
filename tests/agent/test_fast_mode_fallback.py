"""Fast mode must not ride along on a model fallback.

A session on Anthropic fast mode pins ``{"speed": "fast"}`` into ``agent.request_overrides``.
When that model's request failed and the turn fell back to a chat-completions provider (a local
Ollama model), the pinned key went with it and the OpenAI client raised
``TypeError: Completions.create() got an unexpected keyword argument 'speed'``; the turn died.

Contract under test:

1. Every route change (fallback, restore, model switch) drops the old model's fast keys and
   re-derives them for the new model through ``resolve_fast_mode_overrides``: a model without
   fast mode gets none, a model with its own fast key gets that key.
2. A fast request refused because the account has no fast access ("Usage credits are required
   for fast mode") retries once on the same model at normal speed, tells the user in one plain
   line, and only a second refusal reaches fallback.
3. The session's fast pill reports the truth after each of those events.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent import fast_mode
from agent.turn_recovery import recover_before_classification
from run_agent import AIAgent
from tui_gateway import server

# Any warning raised while these run fails the test.
pytestmark = pytest.mark.filterwarnings("error")

ANTHROPIC = {"model": "claude-opus-5-5", "provider": "anthropic", "base_url": "https://api.anthropic.com"}
OLLAMA = {"model": "gemma4:31b-cloud", "provider": "ollama", "base_url": "http://127.0.0.1:11434/v1/"}
OPENAI = {"model": "gpt-5.4", "provider": "openai", "base_url": "https://api.openai.com/v1"}
NO_CREDITS = "Usage credits are required for fast mode."


def _fast_anthropic_agent(fallback):
    with (
        patch("tools.schemas.get_tool_definitions", return_value=[]),
        patch("tools.schemas.check_toolset_requirements", return_value={}),
        patch("agent.process_bootstrap.OpenAI"),
    ):
        agent = AIAgent(api_key="test-key", base_url="https://openrouter.ai/api/v1", quiet_mode=True,
                        skip_context_files=True, skip_memory=True, fallback_model=[dict(fallback, api_key="fb-key")])
    agent.client = MagicMock()
    # The session as the fast pill leaves it on Anthropic: tier priority, speed pinned.
    agent.model, agent.provider, agent.api_mode = ANTHROPIC["model"], ANTHROPIC["provider"], "anthropic_messages"
    agent.base_url = agent._anthropic_base_url = ANTHROPIC["base_url"]
    agent.service_tier = "priority"
    agent.request_overrides = {"speed": "fast"}
    return agent


def _fall_back(agent, fallback):
    client = MagicMock()
    client.base_url, client.api_key = fallback["base_url"], "fb-key"
    with (
        patch("agent.chat_completion_helpers._fallback_entry_unavailable_without_network", return_value=None),
        patch("agent.auxiliary_client.resolve_provider_client", return_value=(client, fallback["model"])),
        patch("hermes_cli.model_normalize.normalize_model_for_provider", side_effect=lambda m, p: m),
    ):
        assert agent._try_activate_fallback() is True
    assert (agent.model, agent.provider) == (fallback["model"], fallback["provider"])


def _wire_kwargs(agent):
    from agent.chat_completion_helpers import _build_api_kwargs_for_mode
    agent._cached_system_prompt = "SYS"
    return _build_api_kwargs_for_mode(agent, [{"role": "user", "content": "hi"}], [])


def _pill(agent):
    return server._session_info(agent, {"session_key": "k", "agent": agent})["fast"]


class _NoCreditsError(Exception):
    """The 12/3 refusal: a 429 that names fast mode and carries no fast-limit headers."""

    def __init__(self):
        super().__init__(NO_CREDITS)
        self.status_code = 429
        self.body = {"type": "error", "error": {"type": "rate_limit_error", "message": NO_CREDITS}}
        self.response = SimpleNamespace(headers={})


def test_fallback_from_fast_anthropic_to_chat_completions_sends_no_fast_keys():
    agent = _fast_anthropic_agent(OLLAMA)
    assert _pill(agent) is True

    _fall_back(agent, OLLAMA)

    assert agent.api_mode == "chat_completions"
    assert agent.request_overrides.get("speed") is None
    assert agent.request_overrides.get("service_tier") is None
    kwargs = _wire_kwargs(agent)
    assert "speed" not in kwargs and "service_tier" not in kwargs
    assert "speed" not in (kwargs.get("extra_body") or {})
    assert "service_tier" not in (kwargs.get("extra_body") or {})
    assert _pill(agent) is False


def test_fallback_to_a_model_with_its_own_fast_key_gets_that_key():
    agent = _fast_anthropic_agent(OPENAI)

    _fall_back(agent, OPENAI)

    assert agent.request_overrides.get("speed") is None
    assert agent.request_overrides.get("service_tier") == "priority"
    assert _pill(agent) is True


def test_restoring_the_primary_puts_its_fast_key_back():
    agent = _fast_anthropic_agent(OLLAMA)
    agent._anthropic_api_key, agent._is_anthropic_oauth = "test-key", False
    # Snapshot taken before the pill went on: restore must re-derive speed, not trust the snapshot.
    agent.request_overrides = {}
    from agent.primary_runtime_snapshot import _snapshot_primary_runtime
    _snapshot_primary_runtime(agent)
    agent.request_overrides = {"speed": "fast"}
    _fall_back(agent, OLLAMA)
    assert agent.request_overrides.get("speed") is None

    assert agent._restore_primary_runtime() is True

    assert agent.model == ANTHROPIC["model"]
    assert agent.request_overrides.get("speed") == "fast"
    assert "service_tier" not in agent.request_overrides
    assert _pill(agent) is True


def test_rescope_keeps_a_callers_non_fast_service_tier():
    agent = SimpleNamespace(model=OLLAMA["model"], provider=OLLAMA["provider"], base_url=OLLAMA["base_url"],
                            api_mode="chat_completions", service_tier="priority",
                            request_overrides={"speed": "fast", "service_tier": "flex", "extra_body": {"k": 1}})
    fast_mode.rescope_fast_overrides(agent)
    assert agent.request_overrides == {"service_tier": "flex", "extra_body": {"k": 1}}


def test_rescope_with_fast_off_drops_every_fast_key():
    agent = SimpleNamespace(model=OPENAI["model"], provider=OPENAI["provider"], base_url=OPENAI["base_url"],
                            api_mode="chat_completions", service_tier=None, request_overrides={"speed": "fast"})
    fast_mode.rescope_fast_overrides(agent)
    assert agent.request_overrides == {}


def test_no_credits_refusal_is_detected_without_limit_headers():
    fast = {"model": ANTHROPIC["model"], "speed": "fast"}
    assert fast_mode.fast_mode_unprovisioned(_NoCreditsError(), fast) is True
    assert fast_mode.fast_mode_unprovisioned(_NoCreditsError(), {"model": ANTHROPIC["model"], "extra_body": {"speed": "fast"}}) is True
    # A normal-speed request refused for credits is not a fast-mode problem.
    assert fast_mode.fast_mode_unprovisioned(_NoCreditsError(), {"model": ANTHROPIC["model"]}) is False
    # A plain rate limit on a fast request is not "no fast access".
    plain = _NoCreditsError()
    plain.args = ("Rate limit exceeded for fast mode, retry later.",)
    plain.body = {"error": {"message": plain.args[0]}}
    assert fast_mode.fast_mode_unprovisioned(plain, fast) is False


def test_no_credits_429_retries_without_fast_on_the_same_model_before_falling_back():
    agent = _fast_anthropic_agent(OPENAI)
    statuses = []
    agent.status_callback = lambda kind, text=None: statuses.append((kind, str(text)))
    fast_kwargs = _wire_kwargs(agent)
    assert fast_kwargs.get("speed") == "fast" or (fast_kwargs.get("extra_body") or {}).get("speed") == "fast"

    retry, prompt = recover_before_classification(
        agent, _NoCreditsError(), messages=[], api_messages=[], api_kwargs=fast_kwargs, active_system_prompt="sys")

    # Retried on the same model, at normal speed, with the one plain line.
    assert (retry, prompt) == (True, "sys")
    assert agent.model == ANTHROPIC["model"]
    assert agent._fast_mode_unavailable_models == {ANTHROPIC["model"]}
    assert statuses == [(fast_mode.FAST_STATUS_KIND, fast_mode.FAST_UNAVAILABLE_NOTICE)]
    retry_kwargs = _wire_kwargs(agent)
    assert "speed" not in retry_kwargs and "speed" not in (retry_kwargs.get("extra_body") or {})
    assert _pill(agent) is False

    # A second refusal on that model is no longer caught here: it goes on to classification/fallback.
    assert recover_before_classification(
        agent, _NoCreditsError(), messages=[], api_messages=[], api_kwargs=fast_kwargs, active_system_prompt="sys",
    )[0] is False
    _fall_back(agent, OPENAI)
    assert agent.request_overrides.get("service_tier") == "priority"
    assert _pill(agent) is True


def test_route_change_status_pushes_session_info_even_when_warnings_are_muted():
    agent = _fast_anthropic_agent(OLLAMA)
    sid = "sid-fast-fallback"
    emitted = []
    with server._sessions_lock:
        server._sessions[sid] = {"session_key": "k", "agent": agent}
    try:
        with (
            patch.object(server, "_emit", side_effect=lambda event, s, payload=None: emitted.append((event, s, payload))),
            patch.object(server, "_agent_presentation_enabled", return_value=False),
        ):
            agent.model = OLLAMA["model"]
            server._agent_status_update(sid, "fallback", "switched")
            server._agent_status_update(sid, "lifecycle", "retrying")
    finally:
        with server._sessions_lock:
            server._sessions.pop(sid, None)
    assert [(e, s) for e, s, _ in emitted] == [("session.info", sid)]
    assert emitted[0][2]["model"] == OLLAMA["model"]
