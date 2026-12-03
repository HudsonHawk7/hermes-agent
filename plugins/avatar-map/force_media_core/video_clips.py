"""Last-frame extract and concat through the sogni-agent CLI. Fail loud; never a hidden fallback."""
import json
import tempfile
from pathlib import Path

from .ffmpeg import strip_audio
from .jobs import run_child
from .local_pictures import PictureRefused
from .local_pictures import allowed_clip
from .output import require_result
from .output import result_path
from .settings import require

EXTRACT_TIMEOUT_S = 60
CONCAT_TIMEOUT_S = 600
VIDEO_OUTPUT = "video_gen.sogni.output_dir"


def clip_roots(output_dir):
    return [(VIDEO_OUTPUT, output_dir)]


def _cli_json(result, action):
    payload = None
    if result.stdout and result.stdout.strip():
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            payload = None
    ok = result.returncode == 0 and isinstance(payload, dict) and payload.get("success") is True
    if not ok:
        detail = ""
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                detail = (error.get("message") or "").strip()
            elif error:
                detail = str(error).strip()
        detail = detail or (result.stderr or "").strip() or (result.stdout or "").strip() or "no output"
        raise RuntimeError(f"{action} failed: {detail}")
    return payload


def extract_last_frame(cli, runner, env, clip, dest, timeout_s=EXTRACT_TIMEOUT_S):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    result = runner([*cli, "-q", "--json", "--extract-last-frame", str(clip), str(dest)], env, timeout_s)
    _cli_json(result, "extract-last-frame")
    if not dest.is_file() or dest.stat().st_size == 0:
        raise RuntimeError(f"extract-last-frame produced no frame at {dest}")
    return dest


def concat_videos(cli, runner, env, dest, clips, timeout_s=CONCAT_TIMEOUT_S):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    argv = [*cli, "-q", "--json", "--concat-videos", str(dest), *[str(path) for path in clips]]
    result = runner(argv, env, timeout_s)
    _cli_json(result, "concat-videos")
    if not dest.is_file() or dest.stat().st_size == 0:
        raise RuntimeError(f"concat-videos produced no movie at {dest}")
    return dest


def make_movie(cfg, profile_home, child_env, *, clips, mute=False, cli=None, runner=run_child):
    """Join clips in order into one mp4 in the video renders folder. Utilities carry no key."""
    _ = profile_home
    output_dir = require(cfg, VIDEO_OUTPUT, str, lambda value: bool(value.strip()))
    if not isinstance(clips, (list, tuple)) or len(clips) < 2:
        raise PictureRefused("stitch needs at least two clips")
    roots = clip_roots(output_dir)
    resolved = []
    for item in clips:
        text = item if isinstance(item, str) else str(item)
        try:
            resolved.append(allowed_clip(text, roots, use="a stitch clip"))
        except FileNotFoundError:
            raise RuntimeError(f"{text} is not a readable local clip") from None
    dest = result_path(output_dir, "sogni", "movie", "mp4")
    if cli:
        cli = list(cli)
    else:
        from .sogni import resolve_cli
        cli = resolve_cli()
    if not cli:
        raise RuntimeError("the sogni-agent CLI was not found (needs node on PATH and "
                           "npm i -g @sogni-ai/sogni-creative-agent-skill)")
    env = child_env("")
    if mute:
        with tempfile.TemporaryDirectory(prefix="force-media-stitch-") as folder:
            joined = Path(folder) / "joined.mp4"
            concat_videos(cli, runner, env, joined, resolved)
            strip_audio(joined, dest)
    else:
        concat_videos(cli, runner, env, dest, resolved)
    path = require_result(dest)
    return {"path": path, "out": path, "clips": [str(p) for p in resolved], "count": len(resolved),
            "mute": bool(mute)}
