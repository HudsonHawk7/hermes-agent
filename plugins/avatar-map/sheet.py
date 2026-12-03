"""The proof sheet: first, mid and last frames of each clip beside the anchor still.

The face proof is a person looking at those frames. This only lays them out.
"""
import json
import shutil
from pathlib import Path

from . import ffmpeg
from . import normalize

SCHEMA = "force.avatar-map.sheet.v1"


def write_sheet(set_dir, anchor_still, clips):
    """Write proof/sheet.json and first/mid/last pngs next to a copy of the anchor still."""
    set_dir = Path(set_dir)
    proof = set_dir / "proof"
    proof.mkdir(parents=True, exist_ok=True)
    anchor = Path(anchor_still)
    beside = proof / anchor.name
    if anchor.is_file() and anchor.resolve() != beside.resolve():
        shutil.copyfile(anchor, beside)
    rows = []
    for clip in clips:
        path = Path(clip["path"])
        probed = normalize.probe(path)
        last = max(0.0, probed.duration_ms / 1000 - 0.5)
        mid = probed.duration_ms / 2000
        frames = {}
        for name, at in (("first", 0.0), ("mid", mid), ("last", last)):
            dest = proof / f"{clip['id']}-{name}.png"
            ffmpeg.extract_frame(path, dest, at)
            frames[name] = dest.relative_to(set_dir).as_posix()
        rows.append({"id": clip["id"], "anchorStill": beside.name, "frames": frames,
                     "durationMs": probed.duration_ms})
    page = {"schema": SCHEMA, "anchorStill": beside.name, "clips": rows}
    out = proof / "sheet.json"
    out.write_text(json.dumps(page, indent=2) + "\n", encoding="utf-8")
    return out
