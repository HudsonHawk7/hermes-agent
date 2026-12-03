"""The seam rule, measured: a clip's last frame against the still of the pose it claims to end on. The score is
ffmpeg's SSIM (1.0 = the same picture). A clip under ``avatar_map.anchor_match_min`` is set aside and never played;
with that bar unset nothing is set aside and the score is shown as a warning instead, because a missing setting is
never a silent default."""
import re

from . import ffmpeg
from .ffmpeg import NormalizeError
from .normalize import probe

_SSIM_ALL = re.compile(r"All:\s*([0-9.]+)")


def last_frame(clip, dest_png):
    """The clip's final frame as a PNG: the first frame of the clip played backwards, which needs no frame count."""
    source = probe(clip).path
    target = ffmpeg.local_dest(dest_png, f"taking the last frame of {source.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.run([ffmpeg.tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(source), "-vf",
                "reverse", "-frames:v", "1", str(target)], f"taking the last frame of {source.name}")
    return target.resolve()


def anchor_match(clip, still):
    """SSIM between the clip's last frame and the pose still, both at the library size."""
    clip_probe, still_probe = probe(clip), probe(still)
    if (clip_probe.width, clip_probe.height) != (still_probe.width, still_probe.height):
        raise NormalizeError(f"{clip_probe.path.name} is {clip_probe.width}x{clip_probe.height} but the pose still "
                             f"{still_probe.path.name} is {still_probe.width}x{still_probe.height}; "
                             f"normalize both to avatar_map.size first")
    result = ffmpeg.run([ffmpeg.tool("ffmpeg"), "-hide_banner", "-i", str(clip_probe.path), "-i",
                         str(still_probe.path), "-filter_complex",
                         "[0:v]reverse,trim=end_frame=1,format=yuv420p[a];[1:v]format=yuv420p[b];[a][b]ssim",
                         "-f", "null", "-"], f"comparing {clip_probe.path.name}")
    found = _SSIM_ALL.search(result.stderr)
    if not found:
        raise NormalizeError(f"ffmpeg gave no SSIM score for {clip_probe.path.name}: {result.stderr.strip()[-200:]}")
    return float(found.group(1))


def judge(score, bar):
    """``("ready", None)``, ``("rejected", why)`` or, with no bar set, ``("ready", warning)``."""
    if bar is None:
        return "ready", (f"avatar_map.anchor_match_min is not set: nothing is set aside; "
                         f"the last frame matched the pose at {score:.2f}")
    if score < bar:
        return "rejected", f"last frame matched the pose at {score:.2f}, under avatar_map.anchor_match_min {bar}"
    return "ready", None
