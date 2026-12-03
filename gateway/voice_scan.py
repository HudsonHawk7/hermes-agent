"""The 5-minute auto-scan for stuck chats and stuck mics (t_c5a41e71).

The GM's ask, 12/1 07:3x: "need a way to auto scan for stuck chats or mics".

A stuck chat is a turn that is still pending — queued behind a drain that never
runs, or started and never settled — ten minutes after the scan first saw it.
The admission row carries no clock (``session_admissions`` is a FIFO of
statuses, not a timing table), so the scan remembers when it first saw *this*
row and reports it once that same row is still the session's pending row after
``STUCK_TURN_SECONDS``. That is a real measurement, not a guess from ``seq``,
and a turn that settles between scans simply leaves the watch. The scan never
stops a turn: it names it, and the Desktop offers Stop / Discard on that row.

A stuck mic is a live listener that has heard nothing addressed for
``SILENT_SECONDS``: it is holding the device while the room talks to a TV. The
scan stops it and says so, because a silent listener is what put five noise
lines into Solara's chats on 12/1.

Neither finding touches the transcript. The noise that slipped through is the
other half of this card (an ``/undo N`` prompt on turns the noise predicate from
t_d963e584 flags), and it stays with that predicate.

The scan is read-only apart from stopping a stuck mic. Every report names the
session or the listener so the Desktop can offer Stop / Discard on that row.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from gateway.voice_listener import DEFAULT_SILENT_SECONDS, release, stuck_listener

logger = logging.getLogger(__name__)

#: How often the routine runs (the card's every-5-minutes).
SCAN_INTERVAL_SECONDS = 300

#: A started turn still started this long after the scan first saw it is stuck.
STUCK_TURN_SECONDS = 600

#: A live mic this quiet is holding the device for nobody.
SILENT_SECONDS = DEFAULT_SILENT_SECONDS

#: The line the Desktop shows when the scan stops a mic.
MIC_STOPPED_MESSAGE = "mic stopped: no speech for 2 min"


@dataclass(frozen=True)
class StuckTurn:
    """A turn that started and has not settled across the stuck threshold."""

    session_id: str
    admission_id: str
    request_id: str
    status: str
    waiting_seconds: float

    @property
    def message(self) -> str:
        return f"turn running {round(self.waiting_seconds / 60)} min"


@dataclass(frozen=True)
class StuckMic:
    """A live listener that has heard no addressed speech, now stopped."""

    listener_id: str
    session_id: Optional[str]
    silent_seconds: float
    stopped: bool

    @property
    def message(self) -> str:
        return MIC_STOPPED_MESSAGE


@dataclass(frozen=True)
class ScanReport:
    """One scan: what it found, and what it stopped."""

    stuck_turns: tuple[StuckTurn, ...] = ()
    stuck_mics: tuple[StuckMic, ...] = ()
    scanned_sessions: tuple[str, ...] = ()
    started_watch: dict[str, float] = field(default_factory=dict)

    @property
    def clean(self) -> bool:
        return not self.stuck_turns and not self.stuck_mics


#: ``(session id, admission id) -> monotonic time the scan first saw it started``
_watch: dict[tuple[str, str], float] = {}


def scan(
    authority: Any,
    *,
    now: Optional[float] = None,
    stuck_turn_seconds: float = STUCK_TURN_SECONDS,
    silent_seconds: float = SILENT_SECONDS,
    stop_stuck_mics: bool = True,
) -> ScanReport:
    """One pass: report stuck turns, and stop (and report) a stuck mic.

    ``authority`` is the profile's :class:`gateway.session_authority.SessionAuthority`.
    Nothing is raised: a scan runs beside live traffic, so one unreadable session
    is logged and skipped rather than ending the pass.
    """
    moment = time.monotonic() if now is None else now
    admissions = getattr(getattr(authority, "persistence", None), "admissions", None)
    sessions = getattr(authority, "sessions", {}) or {}

    stuck_turns: list[StuckTurn] = []
    seen_now: set[tuple[str, str]] = set()

    if admissions is not None:
        for session_id in list(sessions):
            try:
                rows = admissions.list(session_id=session_id, pending_only=True)
            except Exception:  # a scan beside live traffic never dies on one session
                logger.warning("[voice-scan] could not read admissions for %s", session_id, exc_info=True)
                continue
            for row in rows:
                key = (session_id, row.admission_id)
                seen_now.add(key)
                first_seen = _watch.setdefault(key, moment)
                waited = moment - first_seen
                if waited >= stuck_turn_seconds:
                    stuck_turns.append(StuckTurn(
                        session_id=session_id,
                        admission_id=row.admission_id,
                        request_id=row.request_id,
                        status=str(row.status),
                        waiting_seconds=waited,
                    ))

    # A row that settled since the last pass leaves the watch with its session.
    for key in list(_watch):
        if key[0] in sessions and key not in seen_now:
            _watch.pop(key, None)

    stuck_mics: list[StuckMic] = []
    silent = stuck_listener(idle_seconds=silent_seconds, now=moment)
    if silent is not None:
        stopped = bool(stop_stuck_mics and release(silent.listener_id))
        stuck_mics.append(StuckMic(
            listener_id=silent.listener_id,
            session_id=silent.session_id,
            silent_seconds=silent.idle_seconds(moment),
            stopped=stopped,
        ))
        logger.info("[voice-scan] %s (listener %s, chat %s)",
                    MIC_STOPPED_MESSAGE, silent.listener_id, silent.session_id or "unknown")

    for turn in stuck_turns:
        logger.info("[voice-scan] %s in %s (admission %s, %s)",
                    turn.message, turn.session_id, turn.admission_id, turn.status)

    return ScanReport(
        stuck_turns=tuple(stuck_turns),
        stuck_mics=tuple(stuck_mics),
        scanned_sessions=tuple(str(session_id) for session_id in sessions),
        started_watch=dict(_watch),
    )


def reset_for_tests() -> None:
    """Forget every watched turn."""
    _watch.clear()
