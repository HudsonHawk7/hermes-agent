"""One live voice listener per machine, bound to one chat (t_c5a41e71).

These are the RED-first tests for the mic-isolation card: a stale or foreign
listener id is refused at admission, a chat switch stops the old listener, and
the scan can see a live listener that has gone silent.
"""

from __future__ import annotations

import pytest

from gateway import voice_listener
from gateway.voice_listener import (
    DEFAULT_SILENT_SECONDS,
    REFUSED_FOREIGN,
    REFUSED_IDENTITY,
    REFUSED_STALE,
    admit_voice_listener,
    claim,
    is_live,
    live,
    mint_listener_id,
    note_addressed,
    release,
    reset_for_tests,
    stuck_listener,
)
from persistence.core.errors import AuthorityRefusal


@pytest.fixture(autouse=True)
def _clean_registry():
    reset_for_tests()
    yield
    reset_for_tests()


# --------------------------------------------------------------------------
# The registry: one live listener, and a takeover kills the old one.
# --------------------------------------------------------------------------


def test_a_claim_with_no_id_mints_one_and_binds_the_chat():
    result = claim(lease="desktop:voice-input:abc", profile="solara", session_id="local-1")

    assert result.replaced is None
    assert result.listener.listener_id
    assert result.listener.listener_id.startswith("desktop:voice-input:abc:")
    assert result.listener.session_id == "local-1"
    current = live()
    assert current is not None and current.listener_id == result.listener.listener_id
    assert is_live(result.listener.listener_id)


def test_a_new_claim_takes_over_and_the_old_listener_is_dead():
    first = claim(profile="solara", session_id="local-a").listener

    second = claim(profile="solara", session_id="local-b")

    assert second.replaced == first.listener_id
    assert not is_live(first.listener_id)
    assert is_live(second.listener.listener_id)
    assert live().session_id == "local-b"


def test_releasing_an_id_that_was_replaced_does_not_take_the_mic_back():
    first = claim(profile="solara", session_id="local-a").listener
    second = claim(profile="solara", session_id="local-b").listener

    assert release(first.listener_id) is False
    assert is_live(second.listener_id)


def test_release_ends_the_claim():
    listener = claim(profile="solara", session_id="local-a").listener

    assert release(listener.listener_id) is True
    assert live() is None
    assert not is_live(listener.listener_id)


def test_a_lease_releases_only_the_claim_it_made():
    from gateway.voice_listener import release_lease

    claim(lease="desktop:voice-input:a", profile="solara", session_id="local-a")
    winner = claim(lease="desktop:voice-input:b", profile="solara", session_id="local-b").listener

    assert release_lease("desktop:voice-input:a") is False
    assert is_live(winner.listener_id)
    assert release_lease("desktop:voice-input:b") is True
    assert live() is None


def test_a_minted_id_is_unique_per_claim():
    first = mint_listener_id("desktop:voice-input:x")
    second = mint_listener_id("desktop:voice-input:x")

    assert first != second


def test_an_absurdly_long_id_is_refused():
    with pytest.raises(AuthorityRefusal) as refused:
        claim("x" * 200)

    assert refused.value.reason == REFUSED_IDENTITY


# --------------------------------------------------------------------------
# Admission: a stale or foreign listener id is refused and nothing is sent.
# --------------------------------------------------------------------------


def test_a_typed_turn_is_never_touched():
    claim(profile="solara", session_id="local-a")

    assert admit_voice_listener({"text": "hi"}, session_id="local-b") is None


def test_a_voice_line_from_the_live_listener_is_accepted():
    listener = claim(profile="solara", session_id="local-a").listener

    accepted = admit_voice_listener(
        {"text": "Solara, open the notes", "voice_turn": True, "listener_id": listener.listener_id},
        session_id="local-a",
    )

    assert accepted == listener.listener_id


def test_a_voice_line_with_a_stale_listener_id_is_refused():
    listener = claim(profile="solara", session_id="local-a").listener
    release(listener.listener_id)

    with pytest.raises(AuthorityRefusal) as refused:
        admit_voice_listener(
            {"text": "still there?", "voice_turn": True, "listener_id": listener.listener_id},
            session_id="local-a",
        )

    assert refused.value.reason == REFUSED_STALE
    assert refused.value.field == "listener_id"


def test_a_voice_line_from_a_listener_that_was_taken_over_is_refused():
    old = claim(profile="solara", session_id="local-a").listener
    claim(profile="aura", session_id="local-b")

    with pytest.raises(AuthorityRefusal) as refused:
        admit_voice_listener(
            {"text": "hello", "voice_turn": True, "listener_id": old.listener_id},
            session_id="local-a",
        )

    assert refused.value.reason == REFUSED_STALE


def test_a_voice_line_in_another_chat_while_the_mic_is_armed_elsewhere_is_refused():
    """The 12/1 incident: the mic belonged to one chat and sound landed in another."""
    claim(profile="solara", session_id="local-a")

    with pytest.raises(AuthorityRefusal) as refused:
        admit_voice_listener({"text": "um", "voice_turn": True}, session_id="local-b")

    assert refused.value.reason == REFUSED_FOREIGN
    assert "local-a" in (refused.value.detail or "")


def test_a_voice_line_with_no_live_listener_is_not_blocked():
    assert admit_voice_listener({"text": "hi", "voice_turn": True}, session_id="local-a") is None


def test_an_accepted_line_stamps_addressed_speech():
    listener = claim(profile="solara", session_id="local-a", now=100.0).listener

    admit_voice_listener(
        {"text": "yes", "voice_turn": True, "listener_id": listener.listener_id},
        session_id="local-a",
    )

    assert live().last_addressed_at > listener.last_addressed_at
    stamped = live()
    assert stamped is not None
    assert stuck_listener(now=stamped.last_addressed_at + 1) is None


def test_a_garbage_listener_id_is_refused_by_name():
    claim(profile="solara", session_id="local-a")

    with pytest.raises(AuthorityRefusal) as refused:
        admit_voice_listener({"text": "hi", "voice_turn": True, "listener_id": "  "}, session_id="local-a")

    assert refused.value.reason == REFUSED_IDENTITY


# --------------------------------------------------------------------------
# The scan: a planted silent listener is found, a chatty one is not.
# --------------------------------------------------------------------------


def test_the_scan_finds_a_listener_with_no_speech_for_two_minutes():
    claim(profile="solara", session_id="local-a", now=0.0)

    silent = stuck_listener(now=DEFAULT_SILENT_SECONDS + 1)

    assert silent is not None
    assert silent.session_id == "local-a"


def test_the_scan_leaves_a_listener_that_is_still_talking_alone():
    listener = claim(profile="solara", session_id="local-a", now=0.0).listener
    note_addressed(listener.listener_id, now=100.0)

    assert stuck_listener(now=159.0) is None
    assert stuck_listener(now=221.0) is not None


def test_the_scan_finds_nothing_when_no_mic_is_armed():
    assert stuck_listener(now=10_000.0) is None
