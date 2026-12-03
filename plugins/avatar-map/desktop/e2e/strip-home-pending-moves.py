"""Drop copied home-call pending make_move clips so the save-popup cannot cover the player.

nextOffer (popup.mjs) opens SaveOverlay for the first home-call segment that is
pending, has a file, and tags.source == make_move. The eval copy used to copy the
live library as-is, so a leftover made-turn-around sat on top of closer-wave-01.
Desk-call pending stays (the demo needs one to refuse). Other sets stay.

usage: strip-home-pending-moves.py <library_dir>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HOME_CALL = "home-call"
MAKE_MOVE = "make_move"


def _pending_make_move(row) -> bool:
    if not isinstance(row, dict):
        return False
    if row.get("state") != "pending":
        return False
    if not row.get("file"):
        return False
    tags = row.get("tags")
    if not isinstance(tags, dict):
        return False
    return tags.get("source") == MAKE_MOVE


def home_call_manifests(library_dir: Path) -> list[Path]:
    found: list[Path] = []
    direct = library_dir / HOME_CALL / "manifest.json"
    if direct.is_file():
        found.append(direct)
    if not library_dir.is_dir():
        return found
    for skin in sorted(p for p in library_dir.iterdir() if p.is_dir()):
        man = skin / HOME_CALL / "manifest.json"
        if man.is_file() and man not in found:
            found.append(man)
    return found


def _drop_file(set_dir: Path, relative) -> None:
    rel = Path(str(relative))
    clip = set_dir / rel
    if clip.is_file():
        clip.unlink()
    raw = set_dir / "raw" / rel.name
    if raw.is_file():
        raw.unlink()


def strip(library_dir: Path) -> list[str]:
    if not library_dir.is_dir():
        raise SystemExit(f"no library at {library_dir}")
    manifests = home_call_manifests(library_dir)
    if not manifests:
        raise SystemExit(f"no home-call set under {library_dir}")
    dropped: list[str] = []
    for man in manifests:
        data = json.loads(man.read_text(encoding="utf-8"))
        rows = data.get("segments")
        if not isinstance(rows, list):
            raise SystemExit(f"{man}: segments must be a list")
        keep = []
        set_dir = man.parent
        changed = False
        for row in rows:
            if _pending_make_move(row):
                _drop_file(set_dir, row.get("file"))
                dropped.append(str(row.get("id") or row.get("file")))
                changed = True
            else:
                keep.append(row)
        if changed:
            data["segments"] = keep
            man.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return dropped


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: strip-home-pending-moves.py <library_dir>")
    dropped = strip(Path(sys.argv[1]))
    print(" ".join(dropped) if dropped else "(none)")


if __name__ == "__main__":
    main()
