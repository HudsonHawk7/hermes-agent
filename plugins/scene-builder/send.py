"""Send a scene card. Does not render. Multi-part video names the PR 213 continue_from + video_stitch seam.

The message is what the pane types into her composer: who / place / outfit /
action, the engine model, its LoRAs with strengths, parts and the quote.
When an outputPath is given, write_sent_recipe places the exact recipe JSON beside it.
When results_root is given and there is no output yet, a receipt JSON is written there.
"""
from .errors import SceneBuilderError, refuse_secrets
from .quote import quote_scene
from . import results as results_mod

CONTINUE_FROM_FOOTER = (
    "Call video_generate for part 1 with this engine. "
    "For each next part, call video_generate with continue_from set to the previous clip's path "
    "(a file in her video renders). Do not set image_url at the same time as continue_from. "
    "Do not run sogni-agent-hermes --extract-last-frame. "
    "After the last part, call video_stitch with the clips in play order."
)


def lora_line(loras):
    """`id strength` pairs in send order, the way the renderer gets them. `none` when empty."""
    rows = []
    for item in loras or []:
        if not isinstance(item, dict):
            continue
        strength = item.get("strength")
        rows.append(f"{item.get('id')} {strength}" if strength is not None else str(item.get("id")))
    return ", ".join(rows) if rows else "none"


def send_scene(body, results_root=None, config=None, *, limits=None, estimator=None):
    """``limits`` and ``estimator`` are the same two the /quote route prices with. Send must price the
    card exactly as the pane just quoted it: without the grid reader a 10.12 s clip cannot snap to the
    measured 10 s row, and without the estimator there is no fallback, so her chat read
    "spark: unknown (no estimate)" under a card the pane had priced (JocastaNu FAIL, PR 228 @ c84d779)."""
    if not isinstance(body, dict):
        raise SceneBuilderError(400, "body must be an object")
    refuse_secrets({k: v for k, v in body.items() if k != "engine"})
    focused = str(body.get("focusedProfile") or "").strip()
    if not focused:
        raise SceneBuilderError(400, "missing required field: focusedProfile", field="focusedProfile")
    kind = str(body.get("kind") or "").strip()
    if kind not in ("picture", "video", "animate"):
        raise SceneBuilderError(
            400, "kind must be picture, video, or animate", field="kind"
        )
    send_to = str(body.get("sendTo") or "").strip()
    if not send_to:
        raise SceneBuilderError(400, "missing required field: sendTo", field="sendTo")
    if send_to != focused:
        raise SceneBuilderError(
            409, f"focused profile is {focused}, not {send_to}", field="sendTo"
        )
    quoted = quote_scene(body, limits=limits, estimator=estimator, config=config)
    engine = quoted["engine"]
    parts = quoted["parts"]
    sent = results_mod.sent_recipe(body, quoted)
    sidecar = None
    dest = str(body.get("outputPath") or "").strip()
    if dest:
        sidecar = str(results_mod.write_sent_recipe(dest, sent)).replace("\\", "/")
    elif results_root is not None:
        sidecar = str(results_mod.write_sent_receipt(results_root, sent)).replace("\\", "/")
    card = {
        "schema": "force.scene.v1",
        "kind": kind,
        "sendTo": send_to,
        "engine": engine,
        "parts": parts,
        "spark": quoted["spark"],
        "who": str(body.get("who") or ""),
        "place": str(body.get("place") or ""),
        "action": str(body.get("action") or ""),
        "camera": str(body.get("camera") or ""),
        "wardrobe": str(body.get("wardrobe") or ""),
        "mood": str(body.get("mood") or ""),
        "light": str(body.get("light") or ""),
        "heat": str(body.get("heat") or ""),
        "frame": str(body.get("frame") or ""),
        "whoIds": [str(item) for item in body.get("whoIds") or [] if isinstance(item, str)],
        "lookId": body.get("lookId"),
    }
    lines = [
        f"Scene card for {send_to}.",
        f"kind: {kind}",
    ]
    if kind == "video" and quoted.get("seconds") is not None:
        lines.append(f"length: {quoted['seconds']} s")
    for label, key in (("who", "who"), ("place", "place"), ("outfit", "wardrobe"), ("action", "action"),
                       ("camera", "camera"), ("light", "light"), ("heat", "heat"), ("frame", "frame")):
        if card[key].strip():
            lines.append(f"{label}: {card[key].strip()}")
    lines.append(f"engine.model: {quoted['model']}")
    lines.append(f"loras: {lora_line(sent['loras'])}")
    lines.append(f"parts: {parts}")
    if quoted["spark"].get("total") is not None:
        lines.append(
            f"spark: {quoted['spark']['perPart']} per part, {quoted['spark']['total']} total "
            f"{quoted['spark']['unit']}"
        )
    elif quoted["spark"].get("coveredByPlan"):
        lines.append("spark: covered by plan (no estimate)")
    else:
        lines.append("spark: unknown (no estimate)")
    if kind == "video" and parts > 1:
        lines.append(CONTINUE_FROM_FOOTER)
    message = "\n".join(lines)
    lowered = message.lower()
    if "seedream" in lowered or "wan3.0" in lowered or "wan3.0-spicy-video" in lowered:
        raise SceneBuilderError(500, "send message leaked a kind-to-model table")
    return {
        "sessionHint": f"hermes -p {send_to}",
        "message": message,
        "card": card,
        "engine": engine,
        "parts": parts,
        "spark": quoted["spark"],
        "sent": sent,
        "sidecar": sidecar,
    }
