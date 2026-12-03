"""The one way this package runs ffmpeg and ffprobe: found on PATH or a plain error, run as a child with the
package's secrets scrubbed from its environment, and every output path checked to be a full local path before it
reaches the command line (a leading dash would be read as an option, a link or a network path would leave the
machine)."""
import os
import shutil
from pathlib import Path

from .force_media_core.jobs import run_child
from .force_media_core.jobs import without_secret_names
from .force_media_core.sogni import PACKAGE_SECRET_NAMES

CLIP_TIMEOUT_S = 120


class NormalizeError(RuntimeError):
    pass


def tool(name):
    found = shutil.which(name)
    if not found:
        raise NormalizeError(f"{name} is not on PATH; the avatar map converts and checks every clip with ffmpeg, "
                             f"so install it and put ffmpeg and ffprobe on PATH")
    return found


def run(argv, what):
    result = run_child(argv, without_secret_names(dict(os.environ), PACKAGE_SECRET_NAMES), CLIP_TIMEOUT_S)
    if result.returncode != 0:
        tail = result.stderr.strip().splitlines()[-3:]
        raise NormalizeError(f"{what} failed (ffmpeg exit {result.returncode}): " + " | ".join(tail))
    return result


def local_dest(dest, what):
    """``dest`` as a Path, only when it is a full path on a local drive: never relative, never a dash-led token,
    never a link or a network path. Windows-only by construction: it requires a drive letter, which is where the
    avatar map runs (Ilum); a POSIX root path is refused as not local."""
    text = str(dest)
    path = Path(text)
    if (not path.is_absolute() or not path.drive or text.startswith("-")
            or text.replace("/", "\\").startswith("\\\\")):
        raise NormalizeError(f"the output path for {what} must be a full local path, not {text!r}")
    return path


def extract_frame(src, dest, at_s):
    """One frame at at_s seconds, as a png beside the sheet. A missing clip fails loud."""
    dest = local_dest(dest, "a frame of " + Path(src).name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    run([tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
         "-ss", format(max(0.0, at_s), ".3f"), "-frames:v", "1", str(dest)],
        what="a frame of " + Path(src).name)
    if not dest.is_file() or dest.stat().st_size == 0:
        raise NormalizeError("ffmpeg wrote no frame of " + str(src))
    return dest
