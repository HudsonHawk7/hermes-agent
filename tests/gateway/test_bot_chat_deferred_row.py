"""A bot click writes no chat: a deferred create's row waits for the first prompt.

GM 12/1: switching bots left empty chats behind. The Desktop's Bot Chat mint is a view-only
click that sends ``title: 'Bot Chat'`` and ``hidden: true``; the row used to be written by
that create, so every roster click stored a 0-message chat. With ``defer_row`` the create
hands back a live runtime and stores NOTHING; the row is born on the first ``prompt.submit``,
already titled and already hidden, and a click that never sends leaves nothing behind.

An explicit create that does not ask to defer keeps writing its row at create time (the CLI's
``-c <title> --create-if-missing``, a peer DM, a seeded create): only the caller that opts in
changes.

Real: SessionStore/SessionAuthority/AuthorityConnection, the real ``session.create`` dispatch,
the real store. Seam: ``authority.submit`` is a stub (no turn runs; the test asserts the row's
state AT admission, which is the "first prompt" itself).
"""
import pytest

from tests.fixtures.storage_read import session_row
from tests.gateway.test_session_follow_profile_config import _owner

pytestmark = pytest.mark.usefixtures('authority_cwd_in_tmp')


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A profile home the create can stamp (the owner fixture reads ``config.yaml`` from it)."""
    from gateway import run
    home = tmp_path / 'profile'
    home.mkdir()
    monkeypatch.setattr(run, '_hermes_home', home)
    return home


async def _click(owner, home, request_id, **extra):
    """The Desktop's roster click: a titled, hidden create that sends nothing."""
    return await owner.dispatch({'id': request_id, 'method': 'session.create', 'params': dict(
        request_id=request_id, source='gui', cwd=str(home), follow_profile_config=True,
        title='Bot Chat', hidden=True, **extra)})


def _bot_chat_ids(store):
    """Every stored row titled ``Bot Chat``: the click must store none, the first prompt exactly one."""
    from tests.fixtures.storage_holder import raw_holder
    rows = raw_holder(store.persistence)._read_all(
        "SELECT id FROM sessions WHERE title = 'Bot Chat' ORDER BY id")
    return [row[0] for row in rows]


async def _first_prompt(owner, authority, store, sid, monkeypatch):
    """Send the first prompt and report the row as it stood at admission."""
    from gateway.session_contract import AdmissionReceipt, SessionRef
    seen = {}

    async def stub_submit(actor, submission, **kwargs):
        seen['row'] = session_row(store.persistence, sid)
        return AdmissionReceipt('adm-1', SessionRef(authority.profile_id, sid), 1, 'queued', None,
                                authority.epoch, 1)

    monkeypatch.setattr(authority, 'submit', stub_submit)
    reply = await owner.dispatch({'id': 'send', 'method': 'prompt.submit', 'params': {
        'session_id': sid, 'text': 'hello', 'submission_id': 'sub-1'}})
    assert 'result' in reply, reply
    return seen['row']


@pytest.mark.asyncio
async def test_a_deferred_create_stores_no_row_and_the_first_prompt_writes_exactly_one(home, monkeypatch):
    store, _runner, authority, owner = _owner(home)
    reply = await _click(owner, home, 'click-1', defer_row=True)
    assert 'result' in reply, reply
    sid = reply['result']['session_id']

    # The click: a live runtime the view can mount, and no stored conversation at all.
    assert sid in authority.sessions
    assert session_row(store.persistence, sid) is None

    # Not in the live feed either: a session with no row is not a conversation yet, so the
    # sidebar cannot gain an empty chat from a click.
    listing = await owner.dispatch({'id': 'list', 'method': 'session.list',
                                    'params': {'limit': 50, 'include_hidden': True}})
    assert 'result' in listing, listing
    assert sid not in [row['session_id'] for row in listing['result']['sessions']]

    # The first prompt: the row is written on the way in, titled and hidden, and nothing twice.
    row = await _first_prompt(owner, authority, store, sid, monkeypatch)
    assert row is not None, 'the first prompt must write the deferred row'
    assert row['title'] == 'Bot Chat' and row['hidden'] == 1 and row['message_count'] == 0
    stored = _bot_chat_ids(store)
    assert stored == [sid]

    # Spent: a second prompt is an ordinary prompt on a normal session.
    row = await _first_prompt(owner, authority, store, sid, monkeypatch)
    assert row['title'] == 'Bot Chat' and row['hidden'] == 1
    assert _bot_chat_ids(store) == [sid]


@pytest.mark.asyncio
async def test_the_row_is_written_at_first_prompt_only_once_however_many_prompts_follow(home, monkeypatch):
    """Two sends in one session: the row is written by the first and never re-created."""
    store, _runner, authority, owner = _owner(home)
    reply = await _click(owner, home, 'click-2', defer_row=True)
    sid = reply['result']['session_id']
    first = await _first_prompt(owner, authority, store, sid, monkeypatch)
    second = await _first_prompt(owner, authority, store, sid, monkeypatch)
    assert first is not None and second is not None
    assert first['id'] == second['id'] == sid


@pytest.mark.asyncio
async def test_an_explicit_create_keeps_writing_its_row_at_create(home):
    """No opt-in, no change: a titled create still stores its chat immediately."""
    store, _runner, _authority, owner = _owner(home)
    reply = await _click(owner, home, 'explicit-1')
    assert 'result' in reply, reply
    sid = reply['result']['session_id']
    row = session_row(store.persistence, sid)
    assert row is not None and row['title'] == 'Bot Chat' and row['hidden'] == 1
