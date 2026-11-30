"""A card's ``--model`` / ``--provider`` is a PIN, not a hint.

Measured failure (2026-11-29): every card pinned ``grok-4.7`` / ``xai-oauth`` ran on the profile's
default ``deepseek-v4.1-flash:cloud`` (ollama). The pin reached ``policy.model`` but the session's
frozen config still carried ``fallback_providers: [ollama/deepseek]``, and the managed worker's
construct chain is read from the LIVE profile, so the first refusal from the pinned provider
silently swapped provider, model and billing account.

These tests pin the contract: a pinned launch keeps the named route, drops the profile fallback
chain (frozen config AND construct chain), refuses a GM-gated pin loudly, and a pinned worker never
walks the fallback chain when it resolves its route.
"""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from gateway import session_worker_construct as swc
from gateway.session_kanban import kanban_launch_policy
from hermes_cli.config import DEFAULT_CONFIG

PINNED = {'model': 'grok-4.7', 'provider': 'xai-oauth'}
PROFILE_FALLBACK = [{'provider': 'ollama', 'model': 'deepseek-v4.1-flash:cloud'}]


def _task(model: str | None = PINNED['model'], provider: str | None = PINNED['provider']) -> SimpleNamespace:
    return SimpleNamespace(model_override=model, provider_override=provider,
                           reasoning_effort=None, assignee='hera')


def _config() -> dict:
    """A profile like hera's: xai-oauth route with an ollama/deepseek fallback chain."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg['model'] = {'provider': 'xai-oauth', 'default': 'grok-composer-2.5-fast',
                    'base_url': 'https://api.x.ai/v1', 'api_mode': 'codex_responses'}
    cfg['fallback_providers'] = copy.deepcopy(PROFILE_FALLBACK)
    return cfg


def _launch(task=None, cfg=None):
    import os
    return kanban_launch_policy(task or _task(), os.path.abspath('.'), cfg or _config())


# --- the pin rides the policy and the profile chain is dropped -----------------------------

def test_pinned_card_marks_the_pin_and_drops_the_profile_fallbacks():
    policy = _launch()
    assert policy.model == PINNED['model']
    request = json.loads(policy.request_json)
    assert request['pin'] == PINNED
    assert json.loads(policy.config_json)['fallback_providers'] == []
    assert json.loads(policy.config_json)['fallback_model'] is None


def test_unpinned_card_keeps_the_profile_fallbacks():
    policy = _launch(_task(model=None, provider=None))
    assert 'pin' not in json.loads(policy.request_json)
    assert json.loads(policy.config_json)['fallback_providers'] == PROFILE_FALLBACK


def test_launch_policy_does_not_judge_the_gate_it_cannot_see(monkeypatch):
    """A gated pin is the dispatch gate's call, not the launch policy's.

    ``kanban_launch_policy(task, cwd, config, private=None)`` has no board connection, so it cannot
    see a GM Yes on the card. Refusing here would kill an approved card at session creation, after
    dispatch had already admitted it. The authoritative gate is provider-aware, approval-aware and
    fail-closed, and it runs (and parks) before a worker exists: ``dispatch_refuses_gated``.
    """
    def bomb(*_args, **_kwargs):
        raise AssertionError('kanban_launch_policy must not consult models.gm_gated: '
                             'it has no board connection to see the GM Yes')

    monkeypatch.setattr('hermes_cli.gm_gated_models.model_is_gated', bomb)
    gated = _launch(_task(model='claude-fable-9', provider='nous'))
    assert gated.model == 'claude-fable-9'
    assert json.loads(gated.request_json)['pin'] == {'model': 'claude-fable-9', 'provider': 'nous'}


# --- the worker side: no construct chain, no resolution-time fallback ----------------------

def test_pinned_construct_carries_no_fallback_chain():
    authority = SimpleNamespace(runner=SimpleNamespace(_refresh_fallback_model=lambda: list(PROFILE_FALLBACK)))
    pinned = _launch()
    assert swc.pinned_route(pinned) == PINNED
    assert swc._fallback_chain(authority, pinned) is None
    # An ordinary session still gets the profile chain: the pin is what turns it off.
    unpinned = _launch(_task(model=None, provider=None))
    assert swc.pinned_route(unpinned) is None
    assert swc._fallback_chain(authority, unpinned) == PROFILE_FALLBACK


def test_pinned_worker_route_never_walks_the_fallback_chain(monkeypatch):
    seen = {}

    def fake_route_runtime(policy, frozen, model, key, *, fallback=True):
        seen['fallback'] = fallback
        if fallback:
            return ({'provider': 'ollama', 'base_url': 'http://127.0.0.1:11434/v1'}, {'provider': 'ollama'})
        raise RuntimeError('pinned route refused')

    monkeypatch.setattr(swc, 'route_runtime', fake_route_runtime)
    policy = _launch()
    with pytest.raises(RuntimeError, match='pinned route refused'):
        swc.worker_route(policy, {'api_key': None})
    assert seen['fallback'] is False


def test_construct_inputs_for_a_pinned_card_carry_no_fallback_chain(tmp_path, monkeypatch):
    """The owner builds each managed worker's construct from these inputs: empty chain == no swap."""
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    authority = SimpleNamespace(profile_id=str(tmp_path),
                                 runner=SimpleNamespace(_refresh_fallback_model=lambda: list(PROFILE_FALLBACK)))
    inputs = swc.construct_inputs(authority, _launch(), 'chan-1')
    assert inputs['fallback_model'] is None
    unpinned = swc.construct_inputs(authority, _launch(_task(model=None, provider=None)), 'chan-1')
    assert unpinned['fallback_model'] == PROFILE_FALLBACK
