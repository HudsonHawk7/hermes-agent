"""A privacy frame is never history.

Settlement deletes both the staged copy under ``cache/images`` and the admitted copy under
``cache/documents/native-inputs``, even though the vision note names the admitted path,
because a privacy frame keeps no copy past the turn (PR 283 AC3). The non-privacy twin
keeps the history rule honest: an ordinary image the transcript names still survives.
"""

from pathlib import Path

from gateway.platforms import base
from gateway.privacy_images import _pending_by_session, note_privacy_staged
from gateway.session_ingress_media import admit_attachments, release_admission_media
from tests.fixtures.storage_seed import seed_messages, seed_session
from tests.gateway.fixtures.storage_handles import close_storage_handles, storage_handle
from tui_gateway.prompt_attachments import stage_image_bytes

JPEG = b'\xff\xd8\xff privacy frame bytes \xff\xd9'


def _turn(db, *, privacy, session_id='s', request_id='r1', settle=True):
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
