"""Every clip in a library plays at one frame rate and one size with no sound track, so the player never
reconfigures its decoder at a join and a wrongly tagged clip cannot make a noise. ffmpeg does the work (see
``ffmpeg.py``); it is required, and its absence is an error that says so, never a skip."""
import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from . import ffmpeg
from .ffmpeg import NormalizeError

H264 = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]


@dataclass
class Probe:
    path: Path
    fps: float
    width: int
    height: int
    duration_ms: int
    frames: int
    has_audio: bool


def _existing(path):
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"clip not found: {source}")
    return source


def _fps(stream):
    rate = Fraction(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0/1")
    return float(rate) if rate.denominator == 1 else round(float(rate), 3)


def probe(path):
    source = _existing(path)
    result = ffmpeg.run([ffmpeg.tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams",
                         "-show_format", str(source)], f"reading {source.name}")
    data = json.loads(result.stdout)
    video = next((stream for stream in data.get("streams", []) if stream.get("codec_type") == "video"), None)
    if video is None:
        raise NormalizeError(f"{source} has no video stream")
    has_audio = any(stream.get("codec_type") == "audio" for stream in data.get("streams", []))
    duration = float(video.get("duration") or data.get("format", {}).get("duration") or 0)
    frames = int(video.get("nb_frames") or round(duration * _fps(video)))
    return Probe(source.resolve(), _fps(video), int(video["width"]), int(video["height"]), round(duration * 1000),
                 frames, has_audio)


def _video_filter(fps, size):
    width, height = size
    return f"fps={fps},scale={width}:{height}:flags=lanczos,format=yuv420p"


def normalize(src, dest, fps, size):
    """``src`` re-encoded to the library's ``fps`` and ``size`` with its sound stripped (``-an``), written to
    ``dest``; returns the probe of what was written."""
    source = _existing(src)
    target = ffmpeg.local_dest(dest, f"normalizing {source.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.run([ffmpeg.tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
                "-vf", _video_filter(fps, size), "-an", *H264, str(target)], f"normalizing {source.name}")
    return probe(target)


def boomerang(src, dest, fps, size, take_s=None):
    """Forward then backward, so the clip ends on the exact picture it started with. The turning frame is kept
    once, not twice, so the reversal does not hold for a frame. ``take_s`` keeps only the first that many
    seconds of ``src`` before the reverse (so a ~5 s H3 clip can still land inside 2000–6000 ms). The trim
    lives in the filter graph: ffmpeg's ``-t`` before ``-i`` is ignored once filter_complex reads the file."""
    source = _existing(src)
    target = ffmpeg.local_dest(dest, f"boomeranging {source.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    head = ""
    if take_s is not None:
        if take_s <= 0:
            raise NormalizeError(f"boomerang take_s must be above 0, not {take_s}")
        head = f"trim=duration={take_s:.3f},setpts=PTS-STARTPTS,"
    graph = (f"[0:v]{head}{_video_filter(fps, size)},split[a][b];[b]reverse,trim=start_frame=1[r];"
             f"[a][r]concat=n=2:v=1:a=0,setpts=N/({fps}*TB)[v]")
    ffmpeg.run([ffmpeg.tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
                "-filter_complex", graph, "-map", "[v]", "-an", *H264, str(target)], f"boomeranging {source.name}")
    return probe(target)
