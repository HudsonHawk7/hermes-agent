"""Scene-card engines (slice 2): Seedream 5.0 Pro Uncensored pictures and Wan 3.0 Enhanced video.

This is a **separate branch** from the identity-edit path in :mod:`force_media_core.sogni`. The model id
comes from the scene card (``engine.model``) or from an explicit ``model=`` argument -- never from
``image_gen.sogni.identity_model`` -- and nothing here touches ``sogni.MAX_REFERENCES`` (still 2 for the
identity edit). The scene branch takes 1-10 references, which is why it cannot ride on that path.

Every number below is the published Sogni price table (``references/models.md``, read 2026-11-01):

* Seedream 5.0 Pro Uncensored: 13.5 Spark per image up to 2,359,296 pixels (1536x1536) and 27 Spark
  per larger image, plus 0.9 Spark for each context image after the first. Premium Spark only; a Sogni
  Unlimited plan does not cover it.
* Wan 3.0 Enhanced (``wan3.0-spicy-video``): 16 / 32 / 64 Spark per second at 480P / 720P / 1080P,
  ``--target-resolution`` picks the tier, native audio is always on and does not change the rate,
  and a clip is 2-30 s. Loose-reference limits are 10 images.

A quote that cannot be computed is ``unknown`` -- never ``0``, and never a made-up number.
"""
import os

from .cast_roster import BLOCKED_PROFILES
from .local_pictures import PictureRefused

PROVIDER = "sogni"
SEEDREAM = "seedream-5-0-pro-uncensored"
WAN = "wan3.0-spicy-video"
MAX_SCENE_REFS = 10

# Seedream: the price steps on the pixel count, not on the longest side.
SEEDREAM_SPARK = 13.5
SEEDREAM_LARGE_SPARK = 27.0
SEEDREAM_EXTRA_REF_SPARK = 0.9
SEEDREAM_SMALL_PIXELS = 2_359_296
# Seedream takes no LoRAs, no seed, no steps and no negative prompt; sending one is a CLI error.
SEEDREAM_TAKES_LORAS = False

WAN_SPARK_PER_SECOND = {480: 16, 720: 32, 1080: 64}
WAN_TIERS = (480, 720, 1080)
WAN_DEFAULT_TIER = 720
WAN_MIN_SECONDS = 2
WAN_MAX_SECONDS = 30
# Wan 3.0 Enhanced renders native audio on every clip; there is no flag to turn it off.
WAN_SOUND_ALWAYS_ON = True
WAN_TAKES_LORAS = False
# --wan3-ratio values. Hermes' three video aspects map onto the three the story offers.
WAN_RATIO = {"16:9": "16:9", "9:16": "9:16", "1:1": "1:1",
             "landscape": "16:9", "portrait": "9:16", "square": "1:1"}

PLAN = "on her plan"
UNKNOWN = "unknown"
PLAN_UNIT = "plan"
PREMIUM_UNIT = "premiumSpark"

# Live paid Seedream / Wan calls are eval- or lab-profile only: FORCE_MEDIA_LIVE=1 and never a girl's profile.
LIVE_FLAG = "FORCE_MEDIA_LIVE"

LIKENESS_CODE = "4103"


def check_refs(refs, *, what="a scene picture"):
    """At most 10 references. More than that is refused with a plain error -- never silently trimmed."""
    items = list(refs or ())
    count = len([item for item in items if item is not None and (not isinstance(item, str) or item.strip())])
    if count > MAX_SCENE_REFS:
        raise PictureRefused(f"at most {MAX_SCENE_REFS} reference pictures fit {what}; got {count}. "
                             f"None were dropped, so remove some and ask again")
    return count


def ref_legend(cast):
    """``["Image 1 = <name>", "Image 2 = <name>"]``: 1-based, in slot order, left to right."""
    people = list(cast or ())
    if len(people) > MAX_SCENE_REFS:
        raise PictureRefused(f"at most {MAX_SCENE_REFS} people fit one scene; got {len(people)}")
    ordered = sorted(enumerate(people, start=1),
                     key=lambda pair: (pair[1].get("slot") if isinstance(pair[1], dict) else None) or pair[0])
    legend = []
    for position, person in enumerate((entry for _, entry in ordered), start=1):
        person = person if isinstance(person, dict) else {}
        name = person.get("displayName") or person.get("characterId") or str(person.get("role") or "").split("=")[-1]
        name = str(name).strip() or "someone"
        legend.append(f"Image {position} = {name}")
    return legend


def seedream_spark(width, height, ref_count):
    """13.5 Spark up to 2,359,296 pixels, 27 above, plus 0.9 for each reference after the first.

    ``None`` when the size or the reference count is not something this table can price."""
    if not (isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0):
        return None
    if not isinstance(ref_count, int) or isinstance(ref_count, bool):
        return None
    if not 1 <= ref_count <= MAX_SCENE_REFS:
        return None
    base = SEEDREAM_SPARK if width * height <= SEEDREAM_SMALL_PIXELS else SEEDREAM_LARGE_SPARK
    return round(base + SEEDREAM_EXTRA_REF_SPARK * (ref_count - 1), 2)


def wan_spark(tier, seconds):
    """16 / 32 / 64 Spark per second at 480p / 720p / 1080p. ``None`` when the clip is not priceable."""
    if isinstance(tier, str) and tier.strip().lower().endswith("p"):
        tier = tier.strip().lower()[:-1]
    try:
        tier = int(tier)
    except (TypeError, ValueError):
        return None
    if tier not in WAN_SPARK_PER_SECOND:
        return None
    if not isinstance(seconds, int) or isinstance(seconds, bool):
        return None
    if not WAN_MIN_SECONDS <= seconds <= WAN_MAX_SECONDS:
        return None
    return WAN_SPARK_PER_SECOND[tier] * seconds


def _engine(model, estimate, *, covered_by_plan):
    return {"provider": PROVIDER, "model": model,
            "spark": {"estimate": estimate,
                      "unit": PLAN_UNIT if covered_by_plan else PREMIUM_UNIT,
                      "coveredByPlan": bool(covered_by_plan)}}


def picture_engine(cfg, *, refs=(), width=None, height=None, model=None):
    """The ``engine`` block for a picture scene card.

    Any face/reference -> Seedream, priced in Premium Spark. Zero references -> the girl's configured
    ``image_gen.sogni.model``, which her plan covers, and no Spark number at all."""
    count = check_refs(refs)
    if count or (isinstance(model, str) and model.strip() == SEEDREAM):
        chosen = (model or SEEDREAM).strip()
        return _engine(chosen, seedream_spark(width, height, count or 1), covered_by_plan=False)
    return _engine(plan_model(cfg, "image_gen"), None, covered_by_plan=True)


def video_engine(cfg, *, tier=None, seconds=None, refs=(), animated=False, model=None):
    """The ``engine`` block for a video scene card: Wan 3 for a new clip, the girl's own i2v model when a
    picture is brought to life."""
    if animated:
        return _engine((model or plan_model(cfg, "video_gen")).strip(), None, covered_by_plan=True)
    chosen = (model or WAN).strip()
    check_refs(refs, what="one clip")
    tier = WAN_DEFAULT_TIER if tier is None else tier
    return _engine(chosen, wan_spark(tier, seconds), covered_by_plan=False)


def plan_model(cfg, section):
    """The girl's configured model for a modality. A missing value is an honest error that names it."""
    try:
        model = cfg[section]["sogni"]["model"]
    except (KeyError, TypeError):
        model = None
    if not isinstance(model, str) or not model.strip():
        raise PictureRefused(f"{section}.sogni.model is not set for this profile, so this scene card cannot "
                             f"name a model for it")
    return model.strip()


def spark_label(engine):
    """What the review shows: ``on her plan``, ``13.5 Premium Spark``, or ``unknown`` -- never ``0``."""
    spark = (engine or {}).get("spark") or {}
    if spark.get("coveredByPlan"):
        return PLAN
    estimate = spark.get("estimate")
    if estimate is None:
        return UNKNOWN
    return f"{estimate:g} Premium Spark"


def is_likeness(text):
    """Sogni error 4103 (likeness and consent agreement) as the CLI reports it: ``4103`` / PERMISSION_REQUIRED."""
    blob = str(text or "")
    return LIKENESS_CODE in blob or "PERMISSION_REQUIRED" in blob


def likeness_message(text=""):
    """Plain words for 4103. It is shown once and never retried."""
    return ("Sogni needs the one-time likeness and consent agreement accepted for Seedream 5.0 Pro Uncensored "
            "before it will make this picture. Accept it in the Sogni app, then ask again. The job was refused, "
            "not retried, and no Spark was spent on it.")


def live_allowed(profile_home, environ=None):
    """``(allowed, why)``: live paid Seedream / Wan runs need a profile that is not a girl's and the explicit flag."""
    env = os.environ if environ is None else environ
    name = os.path.basename(str(profile_home or "").rstrip("\\/")).strip().lower()
    if name in BLOCKED_PROFILES:
        return False, (f"Seedream and Wan do not run on the {name} profile; those cards stay on her own plan models")
    if str(env.get(LIVE_FLAG, "")).strip() != "1":
        return False, (f"live Seedream and Wan calls are off. Set {LIVE_FLAG}=1 on an eval or lab profile to "
                       f"spend Premium Spark")
    return True, ""
