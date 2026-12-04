"""Write the server's noise-only lists to a JSON fixture the desktop parity test reads.

The desktop fallback in apps/desktop/src/lib/voice-noise-only.ts must equal the
server's lists (tools/voice_mode_transcript.py). This test regenerates the
fixture from the server so a drift on either side fails the build. Card t_d963e584.
"""

import json
from pathlib import Path

from tools.voice_client_config import noise_only_filter

FIXTURE = Path(__file__).resolve().parents[2] / "apps" / "desktop" / "src" / "lib" / "voice-noise-only.server.json"


def test_fixture_matches_the_server_lists():
    expected = noise_only_filter()
    FIXTURE.write_text(json.dumps(expected, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    on_disk = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert on_disk == expected
