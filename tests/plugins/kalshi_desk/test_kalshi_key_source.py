"""config.yaml and the profile env are no longer a Kalshi key source.

Before this change ``settings.presence`` read ``kalshi.api_key_id`` / ``kalshi.private_key`` from config.yaml
and the ticket looked up ``KALSHI_API_KEY_ID`` / ``KALSHI_PRIVATE_KEY`` as profile secrets. The only key source
now is the encrypted key store, read on the owner's desk route; agent tools never see even its presence.
"""
from __future__ import annotations

import json

from plugins.kalshi_desk import desk, settings, tools

PLANTED_ID = "planted-key-id-in-config-0001"
PLANTED_PEM = "-----BEGIN PRIVATE KEY-----\nplanted-in-config-yaml\n-----END PRIVATE KEY-----\n"
CFG_WITH_KEYS = {"kalshi": {"api_key_id": PLANTED_ID, "private_key": PLANTED_PEM}}


def test_settings_has_no_config_or_env_key_reader():
    assert not hasattr(settings, "presence")
    assert not hasattr(settings, "SECRET_API_KEY_ID")
    assert not hasattr(settings, "SECRET_PRIVATE_KEY")


def test_a_key_left_in_config_yaml_is_ignored_and_flagged_without_its_value():
    ticket = desk.ticket(CFG_WITH_KEYS)
    text = json.dumps(ticket)
    assert PLANTED_ID not in text and "planted-in-config-yaml" not in text
    assert ticket["api_key_id"] != "set" and ticket["private_key"] != "set"
    assert ticket["config_key_ignored"] is True


def test_the_ticket_takes_key_presence_only_from_the_key_store_answer():
    ticket = desk.ticket({}, key_presence={"api_key_id": "set", "private_key": "set"})
    assert ticket["api_key_id"] == "set" and ticket["private_key"] == "set"
    assert ticket["config_key_ignored"] is False


def test_the_agent_ticket_tool_never_reports_key_state_or_value():
    answer = json.loads(tools.handle("kalshi_ticket", {}, config_reader=lambda: CFG_WITH_KEYS))
    assert answer["ok"] is True
    text = json.dumps(answer)
    assert PLANTED_ID not in text and "planted-in-config-yaml" not in text
    assert answer["api_key_id"] == desk.KEY_NOT_SHOWN and answer["private_key"] == desk.KEY_NOT_SHOWN
