"""t_fd3d8f08 R1: picking a model on a provider that cannot be reached is refused by name, at pick time.

GM 12/1: a pick on an unconnected provider was accepted, stuck in the composer, and every turn then
failed somewhere else. A user-defined provider that DECLARES its key variable (``key_env``) while that
variable is empty has no credential: the pick must fail with the provider's name and the variable, and
nothing is sent. A keyless local endpoint (no ``key_env``) and a provider whose key IS set still switch.
"""

from __future__ import annotations

import pytest

from hermes_cli.model_switch import switch_model

GHOST = {"api": "http://127.0.0.1:9/v1", "name": "Ghost", "api_mode": "chat_completions",
         "key_env": "GHOST_API_KEY", "models": {"ghost-model": {}}}


def _pick(providers: dict, provider: str, model: str):
    return switch_model(model, current_provider="openrouter", current_model="anything", explicit_provider=provider,
                        user_providers=providers, custom_providers=[])


def test_pick_on_provider_whose_key_variable_is_empty_is_refused_by_name(monkeypatch):
    monkeypatch.delenv("GHOST_API_KEY", raising=False)
    result = _pick({"ghost": GHOST}, "ghost", "ghost-model")
    assert not result.success, "a provider with no key behind it was accepted; the pick would stick and every turn fail"
    assert "Ghost" in (result.error_message or ""), result.error_message
    assert "GHOST_API_KEY" in (result.error_message or ""), "the refusal must name the variable the user has to set"


def test_pick_on_same_provider_with_its_key_set_switches(monkeypatch):
    monkeypatch.setenv("GHOST_API_KEY", "test-key-not-a-secret")
    result = _pick({"ghost": GHOST}, "ghost", "ghost-model")
    assert result.success, result.error_message


@pytest.mark.parametrize("entry", [
    {k: v for k, v in GHOST.items() if k != "key_env"},          # keyless local server: no key declared
])
def test_keyless_endpoint_still_switches(monkeypatch, entry):
    monkeypatch.delenv("GHOST_API_KEY", raising=False)
    result = _pick({"ghost": entry}, "ghost", "ghost-model")
    assert result.success, result.error_message
