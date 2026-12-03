"""The cast roster: who may be named, how each is spelled, and which profiles may spend live credits.

Persona names live in ``cast_roster.json`` beside this module, never in Python source, so adding
a cast member is a data edit and no code knows a name. The file ships inside the package, so every
install reads one roster. A missing, unreadable or malformed roster fails loud: no quiet default
roster, because a wrong roster silently names the wrong face.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .settings import SettingsError

ROSTER_FILE = "cast_roster.json"
ROSTER_VERSION = 1
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


@dataclass(frozen=True)
class Roster:
    """The cast roster: the ids the picture tool may name, their display names, the blocked profiles."""

    in_scope_ids: tuple
    display_names: dict
    blocked_profiles: frozenset
    anchor_policy: dict


def roster_path():
    """The roster file that ships with this package."""
    return Path(__file__).resolve().parent / ROSTER_FILE


def _anchor_policy(data, target):
    """The crop policy an identity anchor must satisfy: a face crop, never a full-body pose."""
    raw = data.get("identityAnchor")
    if not isinstance(raw, dict):
        raise SettingsError(f"the cast roster {target} must declare identityAnchor as an object")
    ratio = raw.get("maxAspectRatio")
    side = raw.get("minSide")
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or ratio < 1:
        raise SettingsError(f"identityAnchor.maxAspectRatio in {target} must be a number of 1 or more")
    if isinstance(side, bool) or not isinstance(side, int) or side < 1:
        raise SettingsError(f"identityAnchor.minSide in {target} must be a whole number of pixels")
    return {"maxAspectRatio": float(ratio), "minSide": int(side)}


def load_roster(path=None):
    """Read and validate a roster file. Raises ``SettingsError`` naming the file when it is unusable."""
    target = Path(path) if path is not None else roster_path()
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise SettingsError(f"the cast roster {target} cannot be read: {exc}") from None
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SettingsError(f"the cast roster {target} is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise SettingsError(f"the cast roster {target} must hold a JSON object")
    if data.get("version") != ROSTER_VERSION:
        raise SettingsError(f"the cast roster {target} must declare version {ROSTER_VERSION}")
    entries = data.get("cast")
    if not isinstance(entries, list) or not entries:
        raise SettingsError(f"the cast roster {target} must list at least one cast member")
    ids = []
    names = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise SettingsError(f"every cast member in {target} must be an object")
        cid = entry.get("characterId")
        name = entry.get("displayName")
        if not isinstance(cid, str) or not _ID.match(cid):
            raise SettingsError(f"a cast member in {target} has an invalid characterId {cid!r}")
        if not isinstance(name, str) or not name.strip():
            raise SettingsError(f"cast member {cid} in {target} needs a displayName")
        if cid in names:
            raise SettingsError(f"cast member {cid} appears twice in {target}")
        ids.append(cid)
        names[cid] = name.strip()
    blocked = data.get("liveBlockedProfiles", [])
    if not isinstance(blocked, list) or not all(isinstance(item, str) and item.strip() for item in blocked):
        raise SettingsError(f"liveBlockedProfiles in {target} must be a list of profile names")
    anchor = _anchor_policy(data, target)
    return Roster(tuple(ids), names, frozenset(item.strip().lower() for item in blocked), anchor)


_ROSTER = load_roster()
IN_SCOPE_IDS = _ROSTER.in_scope_ids
IN_SCOPE = frozenset(IN_SCOPE_IDS)
DISPLAY_NAMES = _ROSTER.display_names
BLOCKED_PROFILES = _ROSTER.blocked_profiles
ANCHOR_POLICY = _ROSTER.anchor_policy
