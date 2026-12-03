"""Locked stills for a pack: who + cast, never identity_reference. Model is never defaulted."""
import copy

from .force_media_core import sogni
from .identity import anime_model, still_extras


class StillError(Exception):
    """A still was refused before any picture ran."""


def make_locked_still(cfg, profile_home, read_secret, child_env, *,
                      who, prompt, aspect, look=None, model=None, extra=None,
                      cli=None, runner=None):
    """One still through make_picture. Anime requires a named model; nothing is defaulted."""
    extras = still_extras(who, extra)
    named = model.strip() if isinstance(model, str) and model.strip() else None
    if look == "anime" and not named:
        named = anime_model(cfg)
    if look == "anime" and not named:
        raise StillError("name the anime model; nothing is defaulted")
    work = copy.deepcopy(cfg) if named else cfg
    if named:
        work.setdefault("image_gen", {}).setdefault("sogni", {})["model"] = named
    kwargs = dict(prompt=prompt, aspect=aspect, who=extras.get("who"), cli=cli)
    if runner is not None:
        kwargs["runner"] = runner
    return sogni.make_picture(work, profile_home, read_secret, child_env, **kwargs)
