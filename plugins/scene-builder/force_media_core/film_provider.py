"""Provider-call helpers for the film build: one command, one probe, one speak, one Sogni call.

Kept out of ``tools/film_build.py`` so that file stays under the line ceiling. A timed-out first
Sogni call keeps its original reason when no follow-up can run.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ID = re.compile(
    r"\b([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})\b")
STOPPED_WAITING = "Stopped waiting"
GRACE_S = 20
MIN_FOLLOW_UP_S = 10


class BuildError(RuntimeError):
    """The build cannot go on and the reason is in the message."""


def _run(argv, what, timeout=1800):
    """Run one command and fail loudly; a non-zero exit is never a success."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              errors="replace")
    except subprocess.TimeoutExpired:
        raise BuildError(f"{what} timed out after {timeout}s") from None
    if done.returncode != 0:
        tail = (done.stdout or "") + (done.stderr or "")
        raise BuildError(f"{what} failed (exit {done.returncode}): {tail.strip()[-800:]}")
    return done


def _made(path):
    """A result is a file on disk with bytes in it, not a message that says so."""
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _probe_duration(path):
    done = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "csv=p=0", str(path)], f"ffprobe {path}")
    try:
        return float(done.stdout.strip())
    except ValueError:
        raise BuildError(f"cannot read the duration of {path}") from None


def _probe_fps(path):
    """The frame rate the provider actually wrote, so frames are counted against the truth."""
    done = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "stream=r_frame_rate", "-of", "csv=p=0", str(path)], f"ffprobe {path}")
    raw = (done.stdout or "").strip()
    try:
        numerator, denominator = raw.split("/")
        return float(numerator) / float(denominator)
    except (ValueError, ZeroDivisionError):
        raise BuildError(f"cannot read the frame rate of {path} ({raw!r})") from None


def _speak(endpoint, text, output, language):
    body = json.dumps({"text": text, "output": str(output), "language": language}).encode("utf-8")
    request = urllib.request.Request(endpoint, data=body,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=600) as answer:
            payload = json.loads(answer.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise BuildError(f"the voice endpoint {endpoint} did not answer: {exc}") from None
    if isinstance(payload, dict) and payload.get("ok") is False:
        raise BuildError(f"the voice endpoint refused the line: {payload.get('error')}")
    if not Path(output).is_file():
        raise BuildError(f"the voice endpoint reported success but {output} is not on disk")
    return Path(output)


def _sogni(cli, args, what, out_path, wait_seconds):
    """One provider call; a queued project is followed up to, not given up on.

    ``args`` ends with the separator and the prompt, so the wait window is inserted before
    the separator: anything after it is prompt text, not an option.

    When the first call raises and no follow-up can run, the original reason is the re-raise.
    """
    deadline = time.monotonic() + wait_seconds
    first_window = max(MIN_FOLLOW_UP_S, wait_seconds // 2)
    separator = args.index("--")
    argv = [*cli, *args[:separator], "-t", str(first_window), *args[separator:]]
    first_error = None
    try:
        result = _run(argv, what, first_window + GRACE_S)
    except BuildError as exc:
        result = None
        first_error = exc
    text = f"{result.stdout}\n{result.stderr}" if result else str(first_error or "")
    if not _made(out_path) and STOPPED_WAITING in text:
        found = PROJECT_ID.search(text)
        remaining = int(deadline - time.monotonic())
        if found and remaining >= MIN_FOLLOW_UP_S:
            follow = [*cli, "-q", "--result", found.group(1), "--wait", "-t", str(remaining),
                      "-o", str(out_path)]
            result = _run(follow, f"{what} (follow-up)", remaining + GRACE_S)
            text = f"{result.stdout}\n{result.stderr}"
    if result is None:
        if first_error is not None:
            raise first_error
        raise BuildError(f"{what} failed: {text.strip()[-800:]}")
    if result.returncode != 0:
        raise BuildError(f"{what} failed (exit {result.returncode}): {text.strip()[-800:]}")
    return result
