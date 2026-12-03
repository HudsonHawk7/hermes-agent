"""The prompt bank for the segment maker (video-map DESIGN §6 step 2, STORY §4.3).

One banked wording per clip kind, and every one is talk-safe: these clips run muted mid-call, so nothing in
them moves her mouth as if she were speaking — short, silent by design, worded so nothing looks broken
without lipsync. The model builds her from the anchor still; the wording carries motion only.
S4's build page offers this bank; the plan file carries the final wording it picked.
"""

# every banked prompt ends with this guard. Slow-motion words are not written here; the active style owns them.
from .force_media_core import video_loras
from .force_media_core.settings import SettingsError

TALK_SAFE = "natural movement, calm face, relaxed closed mouth, no speaking, no text"

# a forward clip anchored at the same pose on both ends asks the model to come back to it, then the build
# measures the last frame against the still (DESIGN §6 step 4); appended by the build, never mirrored
FORWARD_RETURN = "then she returns to the starting pose"

_PROMPTS = {
    "base": (
        ("breathe", "she stands still and breathes, shoulders rising"),
        ("blink", "she blinks slowly, gaze soft"),
        ("sway", "she sways a little, shifting her weight from one foot to the other"),
    ),
    "spark": (
        ("laugh", "she laughs once, short and bright, shoulders bouncing"),
        ("eyebrow-raise", "she raises one eyebrow with a playful look"),
        ("head-tilt", "she tilts her head a little, curious"),
        ("nod", "she gives one nod, agreeing"),
        ("wave", "she gives a small wave, hand up then down"),
        ("jump", "she hops once in place, light and quick"),
        ("thinking", "she looks aside thinking, then back"),
    ),
    "closer": (
        ("lean-in", "she leans in closer, warm and intent"),
        ("lean-back", "she eases back and settles in, comfortable"),
        ("hair-tuck", "she tucks a strand of hair behind her ear"),
        ("wave", "she gives a wave, warm and easy"),
        ("hand-to-cheek", "she rests her cheek on her hand, fond"),
    ),
    "bridge": (
        ("stand-up", "she stands up smoothly from where she sat"),
        ("sit-down", "she sits down smoothly onto the seat behind her"),
    ),
}


def kinds():
    return tuple(_PROMPTS)


def entries(kind):
    """[{"variation": ..., "prompt": full talk-safe wording}] for one kind; an unknown kind is a KeyError
    that names it."""
    if kind not in _PROMPTS:
        raise KeyError(f"no prompt bank for segment kind {kind!r} (banked: {', '.join(_PROMPTS)})")
    return [{"variation": variation, "prompt": f"{motion}, {TALK_SAFE}"}
            for variation, motion in _PROMPTS[kind]]

def idle_prompt(motion, persona, asked_s):
    """One idle clip's wording. Her look is the persona record's description, read as data.

    15 seconds snaps to 362 frames, written as 15.08. 15.09 is not a step and is never written.
    """
    if not isinstance(persona, dict):
        raise SettingsError("an idle clip needs a persona record")
    look = persona.get("description")
    if not isinstance(look, str) or not look.strip():
        raise SettingsError("the persona record has no description — her look is not hardcoded")
    frames, label = video_loras.snap_h3(asked_s)
    if label == "15.09":
        raise SettingsError("15.09 is not an H3 step and must not be written")
    motion = motion.strip()
    return "\n".join([
        f"First and last frames are the same still. One continuous shot, {label} seconds.",
        "integrated_multimodal_description: " + look.strip() + " " + motion
        + " Natural movement at real speed, never slow motion. Closed mouth, no speaking, no text."
        + " She settles back into the starting pose.",
        "overall_soundscape: only our voices and the room",
        "non_diegetic_music: N/A",
    ])
