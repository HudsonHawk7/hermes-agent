"""The desktop reads the noise-only word list from the server, so there is one list.

tools/voice_mode_transcript.py owns the sets; tools/voice_client_config.py ships
them to the desktop in the direct-STT payload, the same route the Whisper
hallucination filter already uses. Card t_d963e584.
"""

from tools.voice_client_config import noise_only_filter
from tools.voice_mode_transcript import _NOISE_FILLER, _NOISE_LONE_TOKEN, _NOISE_NON_SPEECH


def test_noise_filter_ships_the_servers_own_lists():
    payload = noise_only_filter()

    assert sorted(payload["non_speech"]) == sorted(_NOISE_NON_SPEECH)
    assert sorted(payload["filler"]) == sorted(_NOISE_FILLER)
    assert sorted(payload["lone_tokens"]) == sorted(_NOISE_LONE_TOKEN)


def test_noise_filter_is_carried_by_the_direct_stt_payload():
    from tools import voice_client_config as vcc

    # _direct() is the one builder every provider uses; the field must ride it.
    built = vcc._direct("openai", "groq", "https://example.invalid", "k", "m",
                        hallucination_filter=vcc.stt_hallucination_filter(),
                        noise_only=vcc.noise_only_filter())

    assert built["noise_only"]["non_speech"]
    assert "music" in built["noise_only"]["non_speech"]
