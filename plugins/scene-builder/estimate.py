"""The cost line's number from the CLI's own estimate (``sogni-agent --estimate-video-cost --json``).

Used only when the measured table has no row for the engine at that length. Needs the profile's Sogni
key the same way a render does (``credentials.resolve`` + ``child_environment``); without a wired
profile the estimate is a named reason, never a number. The CLI reads ``estimate.spark`` (or ``.token``).
"""
from __future__ import annotations

import json

from .errors import SceneBuilderError
from .force_media_core import credentials
from .force_media_core.jobs import run_child
from .force_media_core.sogni import LOCAL_KEY_NAME, PROVIDER, resolve_cli

PROMPT = "scene builder cost quote"
TIMEOUT_S = 120
SOURCE = "sogni-agent --estimate-video-cost"


def estimate_argv(cli, model, seconds, *, frames=None, loras=(), size=None, no_filter=False, ref=None):
    """Ask the CLI for a cost. sogni-agent 3.60.4 takes ``--duration`` as a whole number of seconds only
    (``--duration must be an integer``); a grid length is fractional, so those quotes pass ``--frames``
    (the count GET /limits already read from the same CLI's grid)."""
    argv = [*cli, "-q", "--video", "-m", model]
    if size:
        argv += ["-w", str(int(size[0])), "-h", str(int(size[1]))]
    if frames is not None:
        argv += ["--frames", str(int(frames))]
    else:
        argv += ["--duration", str(int(seconds))]
    for item in loras:
        argv += ["--lora", str(item["id"]), "--lora-strength", str(item["strength"])]
    if no_filter:
        argv.append("--no-filter")
    if ref:
        argv += ["--ref", str(ref)]
    argv += ["--estimate-video-cost", "--json", "--", PROMPT]
    return argv


def parse_estimate(stdout, stderr=""):
    """``(spark, reason)``: the number from the CLI's ``video-cost`` JSON, or the CLI's own error text."""
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if data.get("type") == "video-cost" and isinstance(data.get("estimate"), dict):
            est = data["estimate"]
            raw = est.get("spark", est.get("token"))
            try:
                return float(raw), None
            except (TypeError, ValueError):
                return None, f"the CLI estimate carried no spark number: {json.dumps(est)[:200]}"
        if data.get("error"):
            return None, str(data["error"])[:300]
    tail = (stderr or stdout or "").strip().splitlines()
    return None, (tail[-1][:300] if tail else "the CLI printed no estimate")


def cli_estimate(engine, seconds, *, profile, frames=None, size=None, ref=None, cli=None, runner=run_child):
    """``{"spark", "reason", "source"}`` for one part of ``engine`` at ``seconds``.

    ``profile`` is ``(home, read_secret, child_env)`` as render.hermes_profile returns, or None when the
    router has no profile wired (the reason says so).
    """
    model = str(engine.get("model") or "").strip()
    if not model:
        raise SceneBuilderError(400, "missing required field: engine.model", field="engine.model")
    if profile is None:
        return {"spark": None, "reason": "no profile key is wired for the CLI estimate", "source": SOURCE}
    home, read_secret, child_env = profile
    cli = cli or resolve_cli()
    if cli is None:
        return {"spark": None, "reason": "the sogni-agent CLI was not found", "source": SOURCE}
    try:
        credential = credentials.resolve(PROVIDER, home, LOCAL_KEY_NAME, read_secret)
    except Exception as exc:  # the credential layer names its own reason
        return {"spark": None, "reason": str(exc)[:300], "source": SOURCE}
    argv = estimate_argv(cli, model, seconds, frames=frames, loras=engine.get("loras") or [], size=size,
                         no_filter=bool(engine.get("noFilter")), ref=ref)
    result = runner(argv, child_env(credential.key), TIMEOUT_S)
    spark, reason = parse_estimate(result.stdout, result.stderr)
    if reason and credential.key:
        reason = reason.replace(credential.key, "[key]")
    return {"spark": spark, "reason": reason, "source": SOURCE}
