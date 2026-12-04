"""The one live voice listener, and the chat it belongs to (t_c5a41e71).

GM 12/1 07:3x: a listener kept sending sounds into a chat he was not talking
in, and five noise lines landed in Solara's chat as real turns. The mic had no
identity, so nothing could tell "this line came from the chat that owns the
mic" from "this line came from somewhere else".

A live listener is now a named claim bound to exactly ONE (profile, session):

- the claim is made when the mic opens (``POST /api/audio/stt-lease``), which
  is the single signal that means "a mic is live" on this machine;
- the id is minted here, never by the client, so a client cannot invent one;
- one live listener per backend process (one machine, one mic). A new claim
  takes over and the previous id is dead the moment it is replaced;
- ``release`` ends a claim (mic closed, call stopped, chat switched);
- ``admit_voice_listener`` is the admission gate: a spoken line is accepted
  only when it is the live listener's line for the chat that listener is bound
  to. Anything else is refused loudly with a named code and nothing is sent.

Typed turns are never touched: the gate only runs for ``voice_turn`` submits.
A machine with no live listener never refuses anything, so a microphone that
was never armed cannot block a turn.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from persistence.core.errors import AuthorityRefusal

logger = logging.getLogger("gateway.voice_listener")

# A live listener with no addressed speech for this long is a stuck mic: the
# auto-scan stops it ("mic stopped: no speech for 2 min", GM 12/1 card).
DEFAULT_SILENT_SECONDS = 120.0

# Codes the client and the gateway log both compare as strings.
REFUSED_STALE = "voice_listener_stale"
REFUSED_FOREIGN = "voice_listener_foreign"
REFUSED_IDENTITY = "voice_listener_identity"

_MAX_ID = 128


@dataclass(frozen=True)
class VoiceListener:
    """One live claim: who holds the mic, and which chat it was armed in."""

    listener_id: str
    profile: Optional[str]
    session_id: Optional[str]
    lease: Optional[str]
    claimed_at: float
    last_addressed_at: float

    def idle_seconds(self, now: Optional[float] = None) -> float:
        return max(0.0, (time.monotonic() if now is None else now) - self.last_addressed_at)


@dataclass(frozen=True)
class ListenerClaim:
    """The claim just made, plus the id it displaced (None when it was free)."""

    listener: VoiceListener
    replaced: Optional[str]


_lock = threading.Lock()
_live: Optional[VoiceListener] = None


def mint_listener_id(lease: Optional[str] = None) -> str:
    """A fresh id. The lease name is kept only as a readable prefix."""
    prefix = (lease or "voice-listener").strip()[:_MAX_ID - 13] or "voice-listener"
    return f"{prefix}:{uuid.uuid4().hex[:12]}"


def claim(
    listener_id: Optional[str] = None,
    *,
    lease: Optional[str] = None,
    profile: Optional[str] = None,
    session_id: Optional[str] = None,
    now: Optional[float] = None,
) -> ListenerClaim:
    """Make ``listener_id`` (or a freshly minted one) the one live listener.

    A claim is a takeover: the previous listener is released in the same step,
    so there is never a moment with two live listeners.
    """
    global _live

    moment = time.monotonic() if now is None else now
    chosen = (listener_id or "").strip() or mint_listener_id(lease)
    if len(chosen) > _MAX_ID:
        raise AuthorityRefusal(REFUSED_IDENTITY, field="listener_id",
                               detail="longer than 128 characters")
    with _lock:
        replaced = _live.listener_id if _live is not None else None
        listener = VoiceListener(
            listener_id=chosen,
            profile=(profile or None),
            session_id=(session_id or None),
            lease=(lease or None),
            claimed_at=moment,
            last_addressed_at=moment,
        )
        _live = listener
    if replaced and replaced != chosen:
        logger.info("[voice] listener %s took the mic from %s", chosen, replaced)
    return ListenerClaim(listener=listener, replaced=None if replaced == chosen else replaced)


def release(listener_id: Optional[str] = None) -> bool:
    """End a claim. No id releases whatever is live (mic closed, call stopped).

    Releasing an id that is not the live one is a no-op that reports False:
    a stopped listener can never take the mic back from the one that replaced it.
    """
    global _live

    with _lock:
        if _live is None:
            return False
        if listener_id and listener_id != _live.listener_id:
            return False
        released = _live.listener_id
        _live = None
    logger.info("[voice] listener %s released", released)
    return True


def release_lease(lease: Optional[str]) -> bool:
    """End the claim a named lease made — the mic closed on the window that opened it.

    A window that was already replaced cannot release its successor: the lease
    name has to be the live claim's own.
    """
    global _live

    name = (lease or "").strip()
    if not name:
        return False
    with _lock:
        if _live is None or _live.lease != name:
            return False
        released = _live.listener_id
        _live = None
    logger.info("[voice] listener %s released (lease %s)", released, name)
    return True


def live() -> Optional[VoiceListener]:
    with _lock:
        return _live


def is_live(listener_id: Optional[str]) -> bool:
    current = live()
    return bool(listener_id) and current is not None and current.listener_id == listener_id


def bind_session(listener_id: str, session_id: Optional[str]) -> Optional[str]:
    """Bind a live listener to the chat it first spoke in. Returns the bound chat.

    A claim made before the window knows its chat binds on its first accepted
    line; after that the listener is that chat's mic and no other chat's.
    """
    global _live

    with _lock:
        if _live is None or _live.listener_id != listener_id:
            return None
        if _live.session_id is None and session_id:
            _live = VoiceListener(
                listener_id=_live.listener_id,
                profile=_live.profile,
                session_id=session_id,
                lease=_live.lease,
                claimed_at=_live.claimed_at,
                last_addressed_at=_live.last_addressed_at,
            )
        return _live.session_id


def note_addressed(listener_id: str, now: Optional[float] = None) -> bool:
    """Record that the live listener's chat heard a real spoken line."""
    global _live

    moment = time.monotonic() if now is None else now
    with _lock:
        if _live is None or _live.listener_id != listener_id:
            return False
        _live = VoiceListener(
            listener_id=_live.listener_id,
            profile=_live.profile,
            session_id=_live.session_id,
            lease=_live.lease,
            claimed_at=_live.claimed_at,
            last_addressed_at=moment,
        )
        return True


def stuck_listener(
    idle_seconds: float = DEFAULT_SILENT_SECONDS, now: Optional[float] = None
) -> Optional[VoiceListener]:
    """The live listener, when it has had no addressed speech for ``idle_seconds``.

    This is the stuck-mic read for the auto-scan. It never releases anything;
    the caller decides (the scan auto-stops it and says why).
    """
    current = live()
    if current is None or current.idle_seconds(now) < idle_seconds:
        return None
    return current


def admit_voice_listener(payload: Mapping[str, Any], *, session_id: str) -> Optional[str]:
    """Admission gate for one submitted turn. Returns the listener id it accepted.

    Raises :class:`AuthorityRefusal` for a spoken line the live listener did not
    speak in the chat it is bound to. Rules, in order:

    - a typed turn (no ``voice_turn``) is untouched;
    - a line that names a ``listener_id`` must name the LIVE one: a released id,
      a stale id and a taken-over id are all refused (``voice_listener_stale``);
    - a line that names no id must not arrive while the mic is armed for another
      chat (``voice_listener_foreign``) — that is the 12/1 incident exactly;
    - a claim made before the window knew its chat binds to the chat of its first
      accepted line, and to no other afterwards;
    - with no live listener nothing is refused, and an accepted line stamps the
      listener's last addressed speech.
    """
    if not payload.get("voice_turn"):
        return None

    named = payload.get("listener_id")
    if named is not None and (not isinstance(named, str) or not named.strip()):
        raise AuthorityRefusal(REFUSED_IDENTITY, field="listener_id",
                               detail="empty or not a string")

    current = live()

    if named is not None:
        listener_id = named.strip()
        if current is None or current.listener_id != listener_id:
            raise AuthorityRefusal(
                REFUSED_STALE,
                field="listener_id",
                detail=(
                    f"the live listener is {current.listener_id if current else 'none'}"
                ),
            )
        bound_to = bind_session(listener_id, session_id)
        if bound_to != session_id:
            raise AuthorityRefusal(
                REFUSED_FOREIGN,
                field="listener_id",
                detail=f"the mic is armed for {bound_to}",
            )
        note_addressed(listener_id)
        return listener_id

    if current is not None and current.session_id and current.session_id != session_id:
        raise AuthorityRefusal(
            REFUSED_FOREIGN,
            field="listener_id",
            detail=f"the mic is armed for {current.session_id}",
        )
    if current is not None:
        bind_session(current.listener_id, session_id)
        note_addressed(current.listener_id)
    return current.listener_id if current is not None else None


def reset_for_tests() -> None:
    global _live
    with _lock:
        _live = None
