"""Noise-only voice transcripts are never submitted as chat turns.

The same fixture table lives in apps/desktop/src/lib/voice-noise-only.test.ts.
Keep the two word lists in lockstep: one word list, two readers.
"""

import pytest

from tools.voice_mode_transcript import is_noise_only_transcript, noise_only_reason

# Today's card lines are verbatim (the first is abbreviated in the card itself).
NOISE_LINES = [
    "UHHH uHH uHH ...",
    "Cough, cough, cough, cough.",
    "I",
    "Oh",
    "Um",
    "[Music]",
    "(coughing)",
    "uhhh um hmm",
    "mhm",
    "*sigh*",
    "BLANK_AUDIO",
    "background noise",
]

REAL_TURNS = [
    "yes",
    "no",
    "okay",
    "stop",
    "Solara?",
    "Oh no, the kettle is on",
    "Um, can you check the build log?",
    "I want the tests rerun",
]


@pytest.mark.parametrize("line", NOISE_LINES)
def test_noise_only_line_is_dropped(line):
    assert is_noise_only_transcript(line) is True, line


@pytest.mark.parametrize("line", REAL_TURNS)
def test_real_turn_is_submitted(line):
    assert is_noise_only_transcript(line) is False, line


def test_empty_transcript_counts_as_noise():
    assert is_noise_only_transcript("") is True
    assert is_noise_only_transcript("   ") is True


def test_reason_names_the_drop_for_the_log_line():
    assert noise_only_reason("Um") == "filler"
    assert noise_only_reason("[Music]") == "non-speech"
    assert noise_only_reason("yes") is None
