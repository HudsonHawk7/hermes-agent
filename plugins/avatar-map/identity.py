"""Anime face lock for stills: ``who`` + cast, never ``identity_reference``.

``identity_reference`` is a face (the picture/clip law). Stills in any look, including
anime, lock her face the same way pictures do: the ``who`` extra plus ``cast_root``.
The anime model (when one is configured) is a style/model, not a second face.
"""

IDENTITY_REFERENCE = "identity_reference"


class IdentityRefused(Exception):
    """The still cannot be generated because a face was smuggled in as a style."""


def still_extras(who, extra=None):
    """kwargs for image_gen. Refuses identity_reference; passes who through when set."""
    payload = dict(extra or {})
    if IDENTITY_REFERENCE in payload and payload[IDENTITY_REFERENCE]:
        raise IdentityRefused("identity_reference is a face; use who")
    payload.pop(IDENTITY_REFERENCE, None)
    if who:
        payload["who"] = who
    return payload


def anime_model(config):
    """The configured anime picture model, or None. Never defaulted."""
    section = config.get("image_gen") if isinstance(config, dict) else None
    sogni = section.get("sogni") if isinstance(section, dict) else None
    if not isinstance(sogni, dict):
        return None
    model = sogni.get("anime_model")
    return model if isinstance(model, str) and model.strip() else None
