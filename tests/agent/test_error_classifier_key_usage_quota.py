"""A capped gateway API key is a billing wall, never a "malformed request".

Measured (2026-11-30 20:48-20:50 CT): the workforce ran on Anthropic through ForceRoute (OmniRoute,
provider ``force-route``, ``anthropic_messages``) behind a key capped at $50/day. When the cap
tripped, OmniRoute answered HTTP 400 on the Messages route:

    This API key reached its daily usage quota (8%). Resets in 12m. Choose another allowed model after reset.

The classifier read every 400 with no known phrase as ``format_error``, so the turn aborted with
"rejected this request as malformed", ran no fallback, and the card crashed. The weekly twin reads
"reached its weekly usage quota"; the USD twin "reached its daily USD usage quota ($x of $y, n%)".

The contract, in the shared classifier so every provider and profile gets it:
  * a 400 or 429 saying "reached its (daily|weekly) (USD )?usage quota" is ``billing``
  * it keeps the recovery of every other billing wall: fallback on, rotate on, never retried in place
  * the provider's own reset time (here "Resets in 12m") rides along as ``reset_at``
  * a genuinely malformed 400 still reads ``format_error``
"""

import time
from types import SimpleNamespace

import pytest

from agent.error_classifier import FailoverReason, classify_api_error

DAILY = ("HTTP 400: This API key reached its daily usage quota (8%). Resets in 12m. "
         "Choose another allowed model after reset.")
WEEKLY = ("HTTP 400: This API key reached its weekly usage quota (100%). Resets in 3d. "
          "Choose another allowed model after reset.")
USD = ("HTTP 400: This API key reached its daily USD usage quota ($50.00 of $50.00, 100%). "
       "Resets in 2h. Choose another allowed model after reset.")
NO_RESET = "HTTP 400: This API key reached its daily usage quota (100%). Choose another allowed model after reset."


class MockAPIError(Exception):
    """An OpenAI/Anthropic SDK status error: message, status, parsed body, response headers."""

    def __init__(self, message, status_code=None, body=None, headers=None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body or {}
        self.response = SimpleNamespace(headers=headers or {})


def _anthropic_body(message: str) -> dict:
    """The Anthropic Messages error envelope a gateway wraps the wall in."""
    return {"type": "error", "error": {"type": "invalid_request_error", "message": message}}


def _classify(message, status=400, *, body=True):
    err = MockAPIError(message, status_code=status, body=_anthropic_body(message) if body else None)
    return classify_api_error(err, provider="custom:force-route", model="claude-sonnet-5-5")


@pytest.mark.parametrize("status", [400, 429])
@pytest.mark.parametrize("with_body", [True, False])
def test_a_forceroute_daily_quota_is_a_billing_wall_not_a_format_error(status, with_body):
    result = _classify(DAILY, status, body=with_body)
    assert result.reason == FailoverReason.billing
    assert result.reason != FailoverReason.format_error
    assert result.retryable is False  # the same key meets the same wall until the reset
    assert result.should_fallback is True  # exactly like Ollama's 429 session limit


@pytest.mark.parametrize("message", [WEEKLY, USD], ids=["weekly", "usd"])
@pytest.mark.parametrize("status", [400, 429])
def test_b_weekly_and_usd_variants_are_billing_walls(message, status):
    result = _classify(message, status)
    assert result.reason == FailoverReason.billing
    assert result.should_fallback is True
    assert result.retryable is False


def test_the_wall_carries_the_providers_reset_time():
    before = time.time()
    result = _classify(DAILY)
    reset_at = (result.error_context or {}).get("reset_at")
    assert isinstance(reset_at, (int, float)), result.error_context
    # "Resets in 12m": about twelve minutes from now, not an invented window.
    assert before + 11 * 60 <= reset_at <= time.time() + 13 * 60


def test_a_wall_without_a_reset_time_is_still_a_billing_wall():
    result = _classify(NO_RESET)
    assert result.reason == FailoverReason.billing
    assert "reset_at" not in (result.error_context or {})


@pytest.mark.parametrize("message", [
    "HTTP 400: tools.3.custom.input_schema: input_schema does not support oneOf, allOf, or anyOf at the top level",
    "HTTP 400: messages.2: tool_use ids were found without tool_result blocks immediately after",
    "HTTP 400: messages.0.content: Input should be a valid list",
], ids=["tool-schema", "tool-result-pairing", "bad-content-shape"])
def test_e_a_genuinely_malformed_400_still_reads_as_malformed(message):
    result = _classify(message)
    assert result.reason == FailoverReason.format_error


@pytest.mark.parametrize("message", [
    "HTTP 400: the quota parameter is not a valid field for this endpoint",
    "HTTP 400: invalid request: usage quota header malformed",
], ids=["quota-param", "quota-header"])
def test_a_400_that_only_mentions_quota_is_not_a_wall(message):
    """Only the gateway's own sentence ("reached its ... usage quota") is a wall."""
    assert _classify(message).reason == FailoverReason.format_error
