"""The GM's MiniMax H3 mix for a desk-call clip (judsons-h3-mix.md).

One place, so a build cannot drift from his order: the flf2v model and the three LoRAs in his
order. His wording lives in the active style, not in this mix.
"""
import copy

MODEL = "minimax-h3-flf2v"
# His order. Strengths are his, not a default the build invented.
LORAS = (
    ("h3-mystic-xxx-v5", 0.5),
    ("h3-better-motion", 0.6),
    ("h3-vbvr-video-reasoning", 0.8),
)


def line():
    """One recipe line a manifest and a CLI run can both show."""
    loras = ", ".join(f"{lora_id} {strength}" for lora_id, strength in LORAS)
    return f"recipe: {MODEL}; LoRAs {loras}"


def apply(cfg):
    """An in-memory copy of cfg whose video seam is this mix. The caller's cfg is not written."""
    work = copy.deepcopy(cfg)
    section = work.setdefault("video_gen", {}).setdefault("sogni", {})
    section["model"] = MODEL
    section["flf2v_model"] = MODEL
    section["loras"] = [{"id": lora_id, "strength": strength} for lora_id, strength in LORAS]
    return work


def apply_prompt(text):
    """Banked wording only. The render seam adds the active style."""
    return (text or "").strip()
