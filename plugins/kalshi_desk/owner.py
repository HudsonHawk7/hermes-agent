"""The one desk that may hold the Kalshi key and send: the owner's default profile home.

A dashboard plugin route runs inside the requesting profile's scope (``_config_profile_scope`` in
``hermes_cli/web_server_dashboard.py``), so ``get_hermes_home()`` there is that profile's home. A named profile
lives at ``<root>/profiles/<name>``; the default profile is the root itself. Anything that is not the default
profile's home is refused before the key store or the connector reads a byte.

This is a check on which home a request is served for. It is not an OS boundary: code running as the same OS
user can still read the same files and ask the same keychain.
"""
from __future__ import annotations

from pathlib import Path

from .errors import KalshiError

DEFAULT_PROFILE = "default"
REFUSAL = ("Live trading and the Kalshi key belong to the owner's own desk (the default profile). "
           "This desk is served for another profile, so it gets neither.")


def owner_desk_name():
    """What the owner's desk is called: the default profile's display name, else its Bot Mode title, else "the
    default profile". A bot's desk names it when it says where Live trading is."""
    from hermes_cli.profiles import read_profile_meta
    from hermes_constants import get_default_hermes_root
    meta = read_profile_meta(get_default_hermes_root())
    return meta.get("display_name") or meta.get("bot_title") or "the default profile"


def require_owner_home(home):
    from hermes_constants import profile_name_for_home
    if home is None or not str(home).strip():
        raise KalshiError(403, REFUSAL, field="profile")
    if profile_name_for_home(home) != DEFAULT_PROFILE:
        raise KalshiError(403, REFUSAL, field="profile")
    return Path(home)
