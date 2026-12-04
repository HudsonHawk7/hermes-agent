"""The 5-minute scan finds a stuck chat and a stuck mic (t_c5a41e71).

Both plants are real: a turn whose answer never returns is a started admission
that never settles, and a live listener that heard nothing is the mic from the
12/1 incident still holding the device after the room moved on.
"""

import asyncio
from types import SimpleNamespace

import pytest

from tests.fixtures.storage_seed import seed_session


async def _authority(tmp_path, monkeypatch, answer):
    from gateway.config import GatewayConfig, Platform
    from gateway.session import SessionSource, SessionStore
    from gateway.session_authority import LiveSession, initialize_session_authority

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = SessionStore(tmp_path / 'sessions', GatewayConfig())
    runner = SimpleNamespace(_session_db=store.persistence, session_store=store, _draining=False,
                             _handle_message=answer, _adapter_for_source=lambda source: None)
    authority = await initialize_session_authority(runner, profile_id='p', instance_id='owner')
    seed_session(authority.persistence, 's', 'telegram')
    authority.sessions['s'] = LiveSession(SessionSource(platform=Platform.TELEGRAM, chat_id='s'), 's')
    return authority


@pytest.fixture(autouse=True)
def _clean_state():
    from gateway.voice_listener import reset_for_tests as reset_listeners
    from gateway.voice_scan import reset_for_tests as reset_scan

    reset_listeners()
    reset_scan()
    yield
    reset_listeners()
    reset_scan()


@pytest.mark.asyncio
async def test_a_quiet_pass_reports_nothing(tmp_path, monkeypatch):
    from gateway.voice_scan import scan

    async def answer(event):
        return 'ok'

    authority = await _authority(tmp_path, monkeypatch, answer)

    report = scan(authority, now=1000.0)

    assert report.clean
    assert report.scanned_sessions == ('s',)


@pytest.mark.asyncio
async def test_the_scan_finds_a_planted_stuck_turn(tmp_path, monkeypatch):
    """A turn that starts and never settles is reported once it is 10 minutes old."""
    from gateway.session_controls import AuthorityConnection
    from gateway.voice_scan import scan

    hang = asyncio.Event()

    async def answer(event):
        await hang.wait()
        return 'never'

    authority = await _authority(tmp_path, monkeypatch, answer)
    connection = AuthorityConnection(authority, object(), {'user_id': 'owner'})
    try:
        await connection.dispatch({'id': 1, 'method': 'session.resume', 'params': {'session_id': 's'}})
        queued = await connection.dispatch({'id': 2, 'method': 'prompt.submit', 'params': {
            'session_id': 's', 'submission_id': 'stuck', 'text': 'are you there?'}})
        assert queued['result']['status'] == 'queued', queued
        for _ in range(50):
            await asyncio.sleep(0)
            if authority.persistence.admissions.list(session_id='s', pending_only=True)[0].status == 'started':
                break
        rows = authority.persistence.admissions.list(session_id='s', pending_only=True)
        assert rows, 'the line was admitted'
        # It is the session's pending head — queued behind a drain that cannot finish,
        # which is the "queue never drains" half of a stuck chat.

        # The first sight of a pending turn only starts the clock.
        assert scan(authority, now=1000.0).stuck_turns == ()
        report = scan(authority, now=1000.0 + 601)

        assert len(report.stuck_turns) == 1, report
        stuck = report.stuck_turns[0]
        assert stuck.session_id == 's'
        assert stuck.admission_id == rows[0].admission_id
        assert stuck.message == 'turn running 10 min'
    finally:
        hang.set()
        await connection.close()


@pytest.mark.asyncio
async def test_the_scan_stops_a_silent_listener_and_says_why(tmp_path, monkeypatch):
    from gateway.voice_listener import claim, live
    from gateway.voice_scan import MIC_STOPPED_MESSAGE, scan

    async def answer(event):
        return 'ok'

    authority = await _authority(tmp_path, monkeypatch, answer)
    listener = claim(lease='desktop:voice-input:abc', profile='p', session_id='s').listener

    started = listener.claimed_at
    report = scan(authority, now=started + 121)

    assert len(report.stuck_mics) == 1, report
    mic = report.stuck_mics[0]
    assert mic.listener_id == listener.listener_id
    assert mic.session_id == 's'
    assert mic.stopped is True
    assert mic.message == MIC_STOPPED_MESSAGE
    assert live() is None, 'a stuck mic is stopped, not merely reported'


@pytest.mark.asyncio
async def test_a_mic_that_heard_addressed_speech_is_left_alone(tmp_path, monkeypatch):
    from gateway.voice_listener import claim, note_addressed
    from gateway.voice_scan import scan

    async def answer(event):
        return 'ok'

    authority = await _authority(tmp_path, monkeypatch, answer)
    listener = claim(lease='desktop:voice-input:abc', profile='p', session_id='s').listener
    note_addressed(listener.listener_id, now=listener.claimed_at + 100)

    report = scan(authority, now=listener.claimed_at + 130)

    assert report.stuck_mics == (), 'speech 30 s ago is not silence'
