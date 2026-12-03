"""A spoken line is admitted only from the chat that owns the mic (t_c5a41e71).

End-to-end through the real ``prompt.submit`` door, so this proves the refusal
happens before anything is sent: no answer runs and no admission row is written.
"""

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
    for key in ('s', 'other'):
        seed_session(authority.persistence, key, 'telegram')
        authority.sessions[key] = LiveSession(SessionSource(platform=Platform.TELEGRAM, chat_id=key), key)
    return authority


@pytest.fixture(autouse=True)
def _clean_registry():
    from gateway.voice_listener import reset_for_tests
    reset_for_tests()
    yield
    reset_for_tests()


@pytest.mark.asyncio
async def test_a_voice_line_for_another_chat_is_refused_while_the_mic_is_armed(tmp_path, monkeypatch):
    """The 12/1 incident: the mic belonged to one chat and its noise landed in another."""
    from gateway.session_controls import AuthorityConnection
    from gateway.voice_listener import REFUSED_FOREIGN, claim

    seen = []

    async def answer(event):
        seen.append(event.text)
        return 'ok'

    authority = await _authority(tmp_path, monkeypatch, answer)
    claim(profile='p', session_id='other')
    connection = AuthorityConnection(authority, object(), {'user_id': 'owner'})
    try:
        await connection.dispatch({'id': 1, 'method': 'session.resume', 'params': {'session_id': 's'}})
        refused = await connection.dispatch({'id': 2, 'method': 'prompt.submit', 'params': {
            'session_id': 's', 'submission_id': 'noise', 'text': 'um', 'voice_turn': True}})
        assert refused['error']['message'] == REFUSED_FOREIGN, refused
        # A typed turn in that chat is untouched.
        typed = await connection.dispatch({'id': 3, 'method': 'prompt.submit', 'params': {
            'session_id': 's', 'submission_id': 'typed', 'text': 'hello'}})
        assert typed['result']['status'] == 'queued', typed
        await authority.sessions['s'].task
    finally:
        await connection.close()

    assert seen == ['hello'], 'the refused line never reached the model'
    rows = {row.request_id for row in authority.persistence.admissions.list(session_id='s', pending_only=False)}
    assert 'noise' not in rows, 'a refused line writes no admission'


@pytest.mark.asyncio
async def test_a_voice_line_with_a_stale_listener_id_is_refused(tmp_path, monkeypatch):
    from gateway.session_controls import AuthorityConnection
    from gateway.voice_listener import REFUSED_STALE, claim, release

    async def answer(event):
        return 'ok'

    authority = await _authority(tmp_path, monkeypatch, answer)
    listener = claim(profile='p', session_id='s').listener
    release(listener.listener_id)
    connection = AuthorityConnection(authority, object(), {'user_id': 'owner'})
    try:
        await connection.dispatch({'id': 1, 'method': 'session.resume', 'params': {'session_id': 's'}})
        refused = await connection.dispatch({'id': 2, 'method': 'prompt.submit', 'params': {
            'session_id': 's', 'submission_id': 'late', 'text': 'still there?',
            'voice_turn': True, 'listener_id': listener.listener_id}})
        assert refused['error']['message'] == REFUSED_STALE, refused
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_a_voice_line_from_the_live_listener_is_admitted(tmp_path, monkeypatch):
    from gateway.session_controls import AuthorityConnection
    from gateway.voice_listener import claim, live

    seen = []

    async def answer(event):
        seen.append(event.text)
        return 'ok'

    authority = await _authority(tmp_path, monkeypatch, answer)
    listener = claim(profile='p', session_id='s').listener
    connection = AuthorityConnection(authority, object(), {'user_id': 'owner'})
    try:
        await connection.dispatch({'id': 1, 'method': 'session.resume', 'params': {'session_id': 's'}})
        accepted = await connection.dispatch({'id': 2, 'method': 'prompt.submit', 'params': {
            'session_id': 's', 'submission_id': 'spoken', 'text': 'Solara, open the notes',
            'voice_turn': True, 'listener_id': listener.listener_id}})
        assert accepted['result']['status'] == 'queued', accepted
        await authority.sessions['s'].task
    finally:
        await connection.close()

    assert seen == ['Solara, open the notes']
    stamped = live()
    assert stamped is not None and stamped.last_addressed_at >= listener.last_addressed_at


@pytest.mark.asyncio
async def test_a_listener_binds_to_the_chat_of_its_first_spoken_line(tmp_path, monkeypatch):
    """A claim made before the window knew its chat binds on its first accepted line."""
    from gateway.session_controls import AuthorityConnection
    from gateway.voice_listener import REFUSED_FOREIGN, claim

    seen = []

    async def answer(event):
        seen.append(event.text)
        return 'ok'

    authority = await _authority(tmp_path, monkeypatch, answer)
    listener = claim(profile='p').listener
    connection = AuthorityConnection(authority, object(), {'user_id': 'owner'})
    try:
        await connection.dispatch({'id': 1, 'method': 'session.resume', 'params': {'session_id': 's'}})
        first = await connection.dispatch({'id': 2, 'method': 'prompt.submit', 'params': {
            'session_id': 's', 'submission_id': 'one', 'text': 'Solara?',
            'voice_turn': True, 'listener_id': listener.listener_id}})
        assert first['result']['status'] == 'queued', first
        await authority.sessions['s'].task
        # The same mic, now bound to 's', can never speak into another chat.
        await connection.dispatch({'id': 3, 'method': 'session.resume', 'params': {'session_id': 'other'}})
        refused = await connection.dispatch({'id': 4, 'method': 'prompt.submit', 'params': {
            'session_id': 'other', 'submission_id': 'two', 'text': 'um',
            'voice_turn': True, 'listener_id': listener.listener_id}})
        assert refused['error']['message'] == REFUSED_FOREIGN, refused
    finally:
        await connection.close()

    assert seen == ["Solara?"], seen
