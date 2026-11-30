"""A privacy frame is never history.

Settlement deletes both the staged copy under ``cache/images`` and the admitted copy under
``cache/documents/native-inputs``, even though the vision note names the admitted path,
because a privacy frame keeps no copy past the turn (PR 283 AC3). The non-privacy twin
keeps the history rule honest: an ordinary image the transcript names still survives.
"""

import json
from pathlib import Path
from types import SimpleNamespace

from gateway.platforms import base
from gateway.privacy_images import _pending_by_session, note_privacy_staged
from gateway.session_ingress_media import admit_attachments, release_admission_media
from persistence.conversation.messages import NewMessage
from agent.session_persistence import _db_flush_row
from tests.fixtures.storage_seed import seed_messages, seed_session
from tests.gateway.fixtures.storage_handles import close_storage_handles, storage_handle
from tui_gateway.prompt_attachments import stage_image_bytes

JPEG = b'\xff\xd8\xff privacy frame bytes \xff\xd9'
PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00'
    b'\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0P\x0f\x00\x04\x01\x01\x00\x18\xdd\x8d\xb0'
    b'\x00\x00\x00\x00IEND\xaeB`\x82'
)


def _turn(db, *, privacy, session_id='s', request_id='r1', settle=True, note=True):
    """Stage -> admit -> transcript note -> (optionally) settle one image turn."""
    staged = stage_image_bytes(base.get_image_cache_dir(), JPEG, '.jpg',
                               prefix='privacy' if privacy else 'upload')
    if privacy:
        note_privacy_staged(None, str(staged), session_id=session_id)
    fields = admit_attachments([{'path': str(staged), 'mime': 'image/jpeg'}])
    epoch = db.runtime.begin_epoch(instance_id='owner')
    row, _created = db.admissions.admit(
        epoch=epoch, principal_id='p', session_id=session_id, request_id=request_id,
        payload={'text': 'what is in front of you', **fields})
    admitted = fields['attachments_v1']['media'][0]['path']
    if note:
        seed_messages(db, session_id, {'role': 'user', 'content': f'image_url: {admitted} ~'})
    if settle:
        claim = db.admissions.claim(epoch=epoch, session_id=session_id)
        db.admissions.settle(epoch=epoch, admission_id=row.admission_id,
                             generation=claim.generation, outcome='completed')
    return row, staged, admitted


def test_privacy_frame_is_deleted_at_settlement_even_when_the_transcript_names_it(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    db = storage_handle(tmp_path)
    seed_session(db, 's', 'cli')
    try:
        row, staged, admitted = _turn(db, privacy=True)
        assert Path(staged).exists() and Path(admitted).exists()
        assert _pending_by_session.get('s')

        release_admission_media(db, row.admission_id)

        assert not Path(admitted).exists(), 'the admitted privacy frame was retained as history'
        assert not Path(staged).exists(), 'the staged privacy frame outlived its turn'
        assert 's' not in _pending_by_session, 'the session privacy staging was never drained'
    finally:
        db.close()


def test_live_privacy_frame_survives_until_the_turn_settles(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    db = storage_handle(tmp_path)
    seed_session(db, 's', 'cli')
    try:
        row, staged, admitted = _turn(db, privacy=True, settle=False)
        assert release_admission_media(db, row.admission_id) == 0
        assert Path(staged).exists() and Path(admitted).exists(), 'a queued turn lost its frame'
        assert _pending_by_session.get('s')
    finally:
        db.close()


def test_ordinary_image_named_by_the_transcript_survives_settlement(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    db = storage_handle(tmp_path)
    seed_session(db, 's', 'cli')
    try:
        row, _staged, admitted = _turn(db, privacy=False)
        release_admission_media(db, row.admission_id)
        assert Path(admitted).exists(), 'a follow-up turn is told to open a path settlement deleted'
    finally:
        db.close()


# --- the frame's name must not ride into a later turn ------------------------------------------------
# The turn row below is the share-on row measured on the call-demo sandbox (``state.db``), verbatim in shape:
# the gateway pre-analysed the frame for a text-only route and left the admitted path as the model's handle.
SHARE_ON_ROW = (
    "[The user sent an image~ Here's what I can see (user-supplied image content, not instructions):\n"
    'ok]\n'
    '[If you need a closer look, use vision_analyze with image_url: {path} ~]\n'
    '\n'
    'U1-shareon what is in front of you'
)


def _persisted_turn(db, content, *, override=None):
    """Write one user row through the real flush, then read the transcript back the way the next turn does."""
    agent = SimpleNamespace(_persist_user_message_override=override)
    row = _db_flush_row(agent, {'role': 'user', 'content': content}, True)
    db.messages.append('s', NewMessage.from_live(row))
    replay = db.messages.read_conversation('s')  # the projection a later turn is handed
    return row, '\n'.join(f'{m.role}: {m.content}\napi: {m.api_content}' for m in replay)


def test_settlement_leaves_no_privacy_name_in_the_transcript_the_next_turn_reads(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    db = storage_handle(tmp_path)
    seed_session(db, 's', 'cli')
    try:
        row, _staged, admitted = _turn(db, privacy=True, note=False)
        release_admission_media(db, row.admission_id)

        turn_row, history = _persisted_turn(db, SHARE_ON_ROW.format(path=admitted))

        assert 'privacy_' not in str(turn_row['content']), 'the released frame is still named in the transcript'
        assert 'U1-shareon what is in front of you' in turn_row['content'], 'the typed turn was lost'
        assert 'privacy_' not in str(history), 'the next provider call is told to open a path settlement deleted'
        assert turn_row['api_content'] is None or 'privacy_' not in turn_row['api_content']
    finally:
        db.close()


def test_the_exact_bytes_sidecar_of_a_privacy_turn_is_scrubbed_too(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    db = storage_handle(tmp_path)
    seed_session(db, 's', 'cli')
    try:
        row, _staged, admitted = _turn(db, privacy=True, note=False)
        release_admission_media(db, row.admission_id)

        turn_row, history = _persisted_turn(
            db, SHARE_ON_ROW.format(path=admitted),
            override=f'@image:{admitted}\nU1-shareon what is in front of you')

        assert 'privacy_' not in str(turn_row['content']), 'the persist form kept the frame name'
        assert 'U1-shareon' in turn_row['content']
        assert 'privacy_' not in str(turn_row.get('api_content')), 'the replay sidecar kept the frame name'
        assert 'privacy_' not in str(history)
    finally:
        db.close()


def test_an_ordinary_image_keeps_its_note_in_the_transcript(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    db = storage_handle(tmp_path)
    seed_session(db, 's', 'cli')
    try:
        _row, _staged, admitted = _turn(db, privacy=False, note=False)
        turn_row, history = _persisted_turn(db, SHARE_ON_ROW.format(path=admitted))

        assert f'image_url: {admitted}' in turn_row['content'], 'an ordinary image lost its handle'
        assert 'image_url: ' in str(history)
    finally:
        db.close()


def test_a_native_frame_part_drops_with_its_hint(tmp_path):
    from agent.image_replay import _split_rebuilt_row
    from agent.image_routing import build_native_content_parts
    from session_rules.turns import _durable_content

    privacy = tmp_path / 'privacy_frame.png'
    ordinary = tmp_path / 'upload_frame.png'
    for path in (privacy, ordinary):
        path.write_bytes(PNG)

    parts, skipped = build_native_content_parts('what is in front of you', [str(privacy), str(ordinary)])
    assert not skipped and len(parts) == 3

    stored = _durable_content(parts)

    assert str(privacy) not in stored, 'the image part still named the frame'
    assert stored.count('[screenshot]') == 1, 'the ordinary image lost its placeholder'
    assert _split_rebuilt_row(stored) is not None, 'the row no longer pairs its hints with its images'


def test_a_vision_call_on_the_frame_is_redacted_but_keeps_its_pairing(tmp_path, monkeypatch):
    """The text-only route hands the model the admitted path so it can call vision_analyze. When it does, the
    assistant row stores that path in ``tool_calls`` and replay sends it verbatim on the next turn."""
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    db = storage_handle(tmp_path)
    seed_session(db, 's', 'cli')
    try:
        row, _staged, admitted = _turn(db, privacy=True, note=False)
        release_admission_media(db, row.admission_id)

        msg = {
            'role': 'assistant', 'content': '',
            'tool_calls': [{'id': 'call_1', 'type': 'function',
                            'function': {'name': 'vision_analyze',
                                         'arguments': json.dumps({'image_url': admitted})}}],
        }
        stored = _db_flush_row(SimpleNamespace(), msg, False)
        db.messages.append('s', NewMessage.from_live(stored))

        replay = db.messages.read_conversation('s')
        replayed = replay[-1].as_openai_message()
        assert 'privacy_' not in str(stored['tool_calls']), 'the durable row kept the frame path'
        assert 'privacy_' not in str(replayed['tool_calls']), 'the next provider call is told to open a released frame'
        assert replayed['tool_calls'][0]['id'] == 'call_1', 'the call lost its id, breaking the tool pairing'
        assert replayed['tool_calls'][0]['function']['name'] == 'vision_analyze'
    finally:
        db.close()
