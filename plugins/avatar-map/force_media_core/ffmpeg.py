"""Local ffmpeg for mute-strip after concat. Fail loud; never a hidden fallback."""
import os
import shutil
import subprocess
from pathlib import Path

from .credentials import PACKAGE_SECRET_NAMES


def tool():
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("ffmpeg was not found on PATH")
    return path


def local_dest(path):
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    return dest


def run(argv, timeout_s):
    env = {}
    for name in ("PATH", "SystemRoot", "WINDIR", "PATHEXT"):
        if name in os.environ:
            env[name] = os.environ[name]
    for name in PACKAGE_SECRET_NAMES:
        env.pop(name, None)
    options = {"env": env, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "shell": False}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        process = subprocess.run(list(argv), timeout=timeout_s, **options)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"ffmpeg did not finish within {timeout_s} seconds") from exc
    if process.returncode != 0:
        err = process.stderr.decode("utf-8", "replace").strip() or "no output"
        raise RuntimeError(f"ffmpeg failed: {err[:300]}")
    return process


def strip_audio(src, dest, *, timeout_s=120):
    src = Path(src)
    dest = local_dest(dest)
    if not src.is_file():
        raise RuntimeError(f"mute source is not a readable clip: {src}")
    run([tool(), "-y", "-i", str(src), "-c:v", "copy", "-an", str(dest)], timeout_s)
    if not dest.is_file() or dest.stat().st_size == 0:
        raise RuntimeError(f"mute produced no clip at {dest}")
    return dest
