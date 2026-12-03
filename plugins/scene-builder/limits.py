"""Clip lengths a model allows, read from the installed sogni-agent CLI, never from a table in code.

The CLI states the H3 frame grid on stderr before it touches the network
(``Adjusted video duration ... renders 124 + n×17 frames at 24fps, so <model> delivers 5.17-15.08s``).
The probe runs with NO key in its environment, so it stops right after that line with
MISSING_CREDENTIALS. A model the CLI does not describe that way has no duration list (never a guess).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .errors import SceneBuilderError
from .force_media_core.jobs import run_child
from .force_media_core.sogni import resolve_cli

PROBE_PROMPT = "scene builder limits probe"
PROBE_TIMEOUT_S = 60
GRID_RE = re.compile(
    r"renders (?P<min>\d+) \+ n×(?P<step>\d+) frames at (?P<fps>\d+)fps, so \S+ delivers "
    r"(?P<smin>\d+(?:\.\d+)?)-(?P<smax>\d+(?:\.\d+)?)s"
)
_CACHE: dict[str, dict] = {}


def clear_cache():
    _CACHE.clear()


def probe_argv(cli, model, *, with_ref=None):
    argv = [*cli, "--video", "-m", model, "--duration", "1"]
    if with_ref:
        argv += ["--ref", str(with_ref)]
    return argv + ["--json", "--", PROBE_PROMPT]


def probe_env(base_env=None):
    """The child environment with every SOGNI_* name dropped and the credentials file pointed nowhere,
    so the probe can only ever read the grid line and then stop at the login step."""
    source = dict(os.environ if base_env is None else base_env)
    env = {key: value for key, value in source.items() if not key.upper().startswith("SOGNI")}
    env["SOGNI_CREDENTIALS_PATH"] = str(Path(env.get("TMPDIR") or env.get("TEMP") or ".") / "scene-builder-no-credentials")
    return env


def parse_grid(text):
    """``{"fps", "framesMin", "framesStep", "secondsMin", "secondsMax"}`` from the CLI's grid line, or None."""
    match = GRID_RE.search(text or "")
    if not match:
        return None
    return {
        "fps": int(match["fps"]),
        "framesMin": int(match["min"]),
        "framesStep": int(match["step"]),
        "secondsMin": float(match["smin"]),
        "secondsMax": float(match["smax"]),
    }


def durations_of(grid):
    """Every frame count on the grid up to secondsMax, with its length in seconds (2 decimals, as the CLI prints)."""
    out = []
    frames = grid["framesMin"]
    while frames / grid["fps"] <= grid["secondsMax"] + 0.005:
        out.append({"frames": frames, "seconds": round(frames / grid["fps"], 2)})
        frames += grid["framesStep"]
    return out


def model_limits(model, *, cli=None, base_env=None, runner=run_child):
    """The CLI's own grid for ``model``: fps, frame min/step, seconds min/max and the duration list."""
    name = str(model or "").strip()
    if not name:
        raise SceneBuilderError(400, "missing required field: model", field="model")
    cached = _CACHE.get(name)
    if cached is not None:
        return dict(cached)
    cli = cli or resolve_cli()
    if cli is None:
        raise SceneBuilderError(503, "the sogni-agent CLI was not found (needs node on PATH and "
                                     "npm i -g @sogni-ai/sogni-creative-agent-skill)", field="cli")
    env = probe_env(base_env)
    result = runner(probe_argv(cli, name), env, PROBE_TIMEOUT_S)
    grid = parse_grid(result.stderr) or parse_grid(result.stdout)
    if grid is None and "--ref" in (result.stdout or "") + (result.stderr or ""):
        # An image-to-video id wants one endpoint before it states the grid. The CLI only opens the file
        # after login, so a path that never exists is enough for the grid line and nothing more.
        result = runner(probe_argv(cli, name, with_ref=env["SOGNI_CREDENTIALS_PATH"] + ".png"), env, PROBE_TIMEOUT_S)
        grid = parse_grid(result.stderr) or parse_grid(result.stdout)
    if grid is None:
        tail = (result.stderr or result.stdout or "").strip().splitlines()
        last = tail[-1][:200] if tail else "no output"
        raise SceneBuilderError(502, f"sogni-agent did not state a frame grid for {name}: {last}", field="model")
    limits = {"model": name, **grid, "durations": durations_of(grid)}
    _CACHE[name] = dict(limits)
    return limits


def seconds_on_grid(limits, seconds):
    """The grid entry whose length matches ``seconds`` (int or 2-decimal float), or None."""
    try:
        wanted = round(float(seconds), 2)
    except (TypeError, ValueError):
        return None
    for item in limits["durations"]:
        if abs(item["seconds"] - wanted) < 0.006:
            return item
    return None
