"""Video LoRA family rules matching sogni-agent 3.60.4.

A LoRA the chosen model cannot load is a named SettingsError at settings time,
not a later CLI refusal. The tests' fake CLI uses the same function.

H3 length is a grid, not a free number of seconds. 15 seconds snaps to 362
frames (15.08 s). 15.09 is not on the grid and is never written.
"""
import math

from .settings import SettingsError

DR34ML4Y_IDS = frozenset({"dr34ml4y", "dr34ml4y-v3"})
DR34ML4Y_MODELS = frozenset({
    "ltx23-22b-fp8_i2v",
    "ltx23-22b-fp8_i2v_dev",
    "ltx23-22b-10eros-v1.4-fp8mixed_i2v",
    "ltx23-22b-10eros-v1.4-fp8_i2v",
})
H3_MAX_PIXELS = 1344 * 768


def is_h3_model(model):
    return str(model or "").strip().lower().startswith("minimax-h3")


def refusal(model, ids):
    """CLI-shaped error text when this LoRA list cannot load on this model, else None."""
    model = (model or "").strip()
    ids = [str(item).strip() for item in ids if str(item).strip()]
    if not ids:
        return None
    dr34 = [item for item in ids if item.lower() in DR34ML4Y_IDS]
    rest = [item for item in ids if item.lower() not in DR34ML4Y_IDS]
    if dr34 and rest:
        return (f'"{dr34[0]}" cannot be stacked with "{rest[0]}"; they belong to different model families')
    if dr34:
        if model not in DR34ML4Y_MODELS:
            return f'"{dr34[0]}" cannot load on "{model}" (LTX-2.3 I2V only)'
        return None
    if not is_h3_model(model):
        return (f'"{ids[0]}" cannot load on "{model}"; MiniMax H3 is the family that loads public video LoRAs '
                f"(dr34ml4y-v3 is LTX-2.3 I2V only)")
    return None


def require_fit(prefix, model, loras):
    msg = refusal(model, [item["id"].strip() for item in loras])
    if msg:
        raise SettingsError(f"{prefix}.loras: {msg}")


def require_h3_size(prefix, model, width, height):
    if not is_h3_model(model):
        return
    if width * height > H3_MAX_PIXELS:
        raise SettingsError(f"{prefix}.sizes: {width}x{height} is above MiniMax H3's 1344x768 canvas")


# MiniMax H3: 5 to 15 seconds, frames on 124+17n. The last legal step is 362
# frames, which is 15.08 s. 15.09 is not a step and must not be sent.
H3_MIN_S = 5
H3_MAX_S = 15
H3_FPS = 24
H3_FRAMES_MIN = 124
H3_FRAMES_STEP = 17
H3_FRAMES_MAX = 362


def seconds_label(frames):
    """Two-decimal length, half up. 362/24 is 15.08, never 15.09."""
    cents = math.floor(frames / H3_FPS * 100 + 0.5)
    return f"{cents // 100}.{cents % 100:02d}"


def snap_h3(asked_s):
    """Nearest legal H3 length for an asked second count. 15 snaps to 362 frames / 15.08 s."""
    if isinstance(asked_s, bool) or not isinstance(asked_s, (int, float)):
        raise SettingsError(f"H3 duration must be a number of seconds, not {asked_s!r}")
    wanted = int(round(float(asked_s) * H3_FPS))
    steps = (wanted - H3_FRAMES_MIN) / H3_FRAMES_STEP
    frames = H3_FRAMES_MIN + max(0, int(steps + 0.5)) * H3_FRAMES_STEP
    if frames > H3_FRAMES_MAX:
        frames = H3_FRAMES_MAX
    return frames, seconds_label(frames)


def require_h3_duration(prefix, model, duration_s, frames=None):
    """Refuse an H3 ask outside 5 to 15 seconds, or frames off 124+17n. Other models are left alone."""
    if not is_h3_model(model):
        return
    if type(duration_s) is not int or duration_s < H3_MIN_S or duration_s > H3_MAX_S:
        raise SettingsError(f"{prefix}: H3 duration must be 5 to 15 seconds, not {duration_s}")
    if frames is None:
        return
    if type(frames) is not int or frames < H3_FRAMES_MIN or (frames - H3_FRAMES_MIN) % H3_FRAMES_STEP:
        raise SettingsError(
            f"{prefix}: H3 frames must be {H3_FRAMES_MIN}+{H3_FRAMES_STEP}n, not {frames}")
    if frames > H3_FRAMES_MAX:
        raise SettingsError(
            f"{prefix}: H3 frames {frames} are past 15.08 s (max {H3_FRAMES_MAX})")


def with_triggers(prompt, loras):
    """Put each LoRA's trigger at the front of the prompt. Missing trigger = the LoRA is sent as-is."""
    words = []
    for item in loras:
        word = item.get("trigger")
        if isinstance(word, str) and word.strip() and word.strip() not in words:
            words.append(word.strip())
    if not words:
        return prompt
    prefix = ", ".join(words)
    text = prompt or ""
    if text.lstrip().lower().startswith(prefix.lower()):
        return text
    return f"{prefix}, {text}" if text else prefix
