"""A create's sessions row can wait for its first prompt (``session.create`` ``defer_row``).

The Desktop's Bot Chat mint opens a chat the user has not written in yet: a roster click with
``title: 'Bot Chat'`` and ``hidden: true``. Writing that row at create time stored a chat on
every click (GM 12/1: switching bots left empty chats behind). With ``defer_row`` the create
reserves and mounts the runtime and stores nothing; the first ``prompt.submit`` writes the row,
carrying the deferred title and hidden flag, so the conversation is born with the user's first
turn and a click that never sends leaves nothing at all.

Which sessions wait is never in memory: the stored receipt carries the flag, so a click, its retry
and the first prompt agree however the process restarted in between.
"""
from __future__ import annotations

import logging
from functools import partial

from gateway.session_policy import created_surface
from gateway.session_runtime_workers import tracked_write
from persistence.core.errors import AuthorityRefusal

log = logging.getLogger(__name__)


def deferred_handle(authority, ref):
    """The handle a ``defer_row`` create's live session answers with before its first prompt.

    Nothing is stored yet (that is the point), so the handle carries the fresh session's own
    numbers: revision 0, generation 0, idle until the first admission is claimed. A session the
    authority is not holding live is not a deferred one, and answers as it always did.
    """
    from gateway.session_contract import SessionHandle
    from gateway.session_persistence import authority_persistence
    if ref.session_id not in authority.sessions:
        return None
    binding = _receipt(authority, ref.session_id)
    if binding is None or not binding.defer_row:
        return None
    return SessionHandle(ref, authority.instance_id, authority.epoch, 0, 0, 'idle')


def _receipt(authority, session_id):
    """*session_id*'s stored create receipt, or None when it has none to read.

    Only a local create leaves one (``defer_row`` is a create field); every other lane answers
    ``storage_unavailable`` for the absent row, which here reads as "nothing was deferred" so a
    turn is never failed by the check.
    """
    from gateway.session_persistence import authority_persistence
    try:
        return authority_persistence(authority).bindings.receipt(session_id)
    except AuthorityRefusal:
        return None


async def write_deferred_row(authority, session_id: str) -> bool:
    """Write the row a ``defer_row`` create held back: called as the first prompt is admitted.

    A session whose create stored its row already (every explicit create) is left exactly as it
    is. A title another chat claimed in the meantime is dropped rather than failing the turn: the
    row is still written, and the auto-titler names it as usual.
    """
    from gateway.session_contract import SessionRef
    from gateway.session_local_title import title_new_session
    from gateway.session_persistence import authority_persistence
    store = authority_persistence(authority)
    binding = _receipt(authority, session_id)
    if binding is None or not binding.defer_row:
        return False
    if store.sessions.get(session_id) is not None:
        return False
    await tracked_write(authority, partial(
        store.bindings.insert_deferred_row, binding=binding,
        created_source=created_surface(binding.policy['source'])))
    title = binding.deferred_title
    hidden = binding.deferred_hidden
    ref = SessionRef(authority.profile_id, session_id)
    if title:
        try:
            await tracked_write(authority, partial(title_new_session, authority, ref, title))
        except AuthorityRefusal as exc:
            if exc.reason != 'admission_conflict':
                raise
            log.warning('deferred create %s lost its title %r to another chat; the row is written untitled',
                        session_id, title)
    if hidden:
        await tracked_write(authority, partial(store.sessions.set_hidden, session_id, True))
    return True
