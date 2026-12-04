"""A Desktop/TUI chat whose picked provider can't sign in must still be told THAT is why it failed.

Field repro (12/1): the picked provider (Nous Portal) had no token, resolution fell back to the
profile's backup, the backup answered "out of credits", and the Desktop error card blamed only the
backup. The messaging gateway already carries the primary's failure (#147212); the Desktop/TUI
agent factory dropped it.

E2E through the real TUI factory (``_make_agent``) against a temp HERMES_HOME, and the real
``AIAgent.run_conversation`` against an in-process fake backup that answers 402 out of credits.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

_CREDITS_BODY = {"error": {"message": "You have no credits remaining. Add credits to continue.",
                           "type": "insufficient_quota", "code": "insufficient_quota"}}


class _OutOfCredits(BaseHTTPRequestHandler):
    calls = 0

    def do_POST(self):
        type(self).calls += 1
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = json.dumps(_CREDITS_BODY).encode()
        self.send_response(402)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a, **_kw):
        pass


@pytest.fixture(scope="module")
def _backup_server():
    # One server for the module: the resolved runtime of an earlier test can outlive it in process
    # caches, and a per-test port would leave a later turn retrying a closed port (connection refused).
    srv = HTTPServer(("127.0.0.1", 0), _OutOfCredits)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    finally:
        srv.shutdown()


@pytest.fixture()
def backup_url(_backup_server):
    _OutOfCredits.calls = 0
    return _backup_server


@pytest.fixture()
def home(tmp_path, monkeypatch, backup_url):
    for var in ("ANTHROPIC_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY",
                "OPENROUTER_API_KEY", "HERMES_INFERENCE_PROVIDER", "HERMES_TUI_PROVIDER", "HERMES_MODEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    # Primary: a provider with no credentials at all. Backup: a reachable endpoint that is out of credits.
    (tmp_path / "config.yaml").write_text(
        "model:\n  provider: anthropic\n  default: claude-opus-4-6\n"
        "auth:\n  adopt_external_logins: false\n"
        "fallback_providers:\n"
        f"  - provider: custom\n    model: gpt-fake\n    base_url: {backup_url}\n    api_key: sk-fixture-not-a-secret\n")
    return tmp_path


def test_tui_resolution_carries_the_primarys_failure(home):
    from agent.primary_auth_fallback import RUNTIME_KEY
    from tui_gateway.server import _resolve_agent_model_runtime

    model, runtime = _resolve_agent_model_runtime(None, None)

    assert model == "gpt-fake"  # resolution really fell back
    failure = runtime.get(RUNTIME_KEY)
    assert failure is not None, "the Desktop/TUI path dropped why the picked provider was skipped"
    assert failure.provider == "anthropic"
    assert failure.relogin == "hermes auth add anthropic"


def test_desktop_failed_turn_leads_with_the_picked_provider_not_the_backup(home):
    from tui_gateway.server import _make_agent

    agent = _make_agent("sid-fixture", "key-fixture")
    result = agent.run_conversation("hello", conversation_history=[], task_id="t")

    assert result["failed"] is True
    assert _OutOfCredits.calls >= 1  # the backup really was asked, and refused for credits
    lead = result["final_response"].split("\n\n", 1)[0]
    # Root cause first: the picked provider can't sign in, with the exact fix.
    assert "Anthropic" in lead and "hermes auth add anthropic" in lead
    # ...and the backup's own problem is still said, not dropped.
    assert "out of credits" in lead
    assert (result.get("primary_auth_failure") or {}).get("relogin") == "hermes auth add anthropic"
