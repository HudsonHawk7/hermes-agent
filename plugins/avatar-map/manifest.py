"""The library on disk: ``<avatar_map.library_dir>/<skin>/library.json`` lists the sets, and each set folder holds
``manifest.json`` (``force.avatar-map.v1``), its pose stills and its clips. The loader checks every field it will
later trust, resolves every file inside the library and never outside it, and reports a clip whose file is gone as
missing rather than ready."""
import json
import os
import re
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path

from .force_media_core.local_pictures import PictureRefused
from .force_media_core.local_pictures import relative_file_text
from .force_media_core.local_pictures import within_folder
from .force_media_core.settings import SettingsError
from .force_media_core.settings import require

SCHEMA = "force.avatar-map.v1"
LIBRARY_SCHEMA = "force.avatar-map.library.v1"
KINDS = ("base", "spark", "closer", "bridge", "enter", "exit")
STATES = ("ready", "pending", "missing", "rejected")
AUDIO = ("muted", "sfx")
MIN_MS, MAX_MS = 2000, 15100   # about 15.1 s: H3's last legal step is 362 frames / 15.08 s
_PLAIN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ManifestError(RuntimeError):
    pass


@dataclass
class Anchor:
    id: str
    name: str
    still: Path


@dataclass
class Segment:
    id: str
    name: str
    kind: str
    anchor_in: str
    anchor_out: str
    file: Path
    duration_ms: int
    loopable: bool
    audio: str
    tags: dict
    state: str
    anchor_match: float | None
    target_set: str | None = None
    recipe: str = ""
    mouth_box: dict | None = None


@dataclass
class SceneSet:
    id: str
    skin: str
    dir: Path
    name: str
    private: bool
    fps: int
    size: tuple
    anchors: dict
    primary_anchor: str
    segments: dict
    never: set = field(default_factory=set)
    weights: dict = field(default_factory=dict)


@dataclass
class Library:
    skin: str
    dir: Path
    sets: dict


# --- settings: every key NULL = off, every error names the key ---

def _unset(cfg, dotted_name):
    """True when the key is absent or null. For every avatar_map key null means "not set", never a default."""
    value = cfg
    for part in dotted_name.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value is None


def _required(cfg, dotted_name, expected_type, rule=lambda value: True):
    if _unset(cfg, dotted_name):
        raise SettingsError(f"{dotted_name} is not set in this profile's config.yaml")
    return require(cfg, dotted_name, expected_type, rule)


DEFAULT_SKIN = "call"


def library_skin(cfg):
    """The folder under library_dir that holds her sets.

    The build writes them under companion.slug. When that slug is set, the tools
    read that folder, so a pending desk-call clip on her slug is visible and can
    refuse with "waiting for the GM". When the slug is unset, the tools keep the
    call/ folder. There is no guess among other folders.
    """
    companion = cfg.get("companion") if isinstance(cfg, dict) else None
    slug = companion.get("slug") if isinstance(companion, dict) else None
    if isinstance(slug, str) and slug.strip():
        return _plain(slug.strip(), "companion.slug")
    return DEFAULT_SKIN


def library_dir(cfg):
    value = _required(cfg, "avatar_map.library_dir", str, rule=lambda text: Path(text.strip()).is_absolute())
    return Path(value.strip())


def library_fps(cfg):
    return _required(cfg, "avatar_map.fps", int, rule=lambda fps: 1 <= fps <= 120)


def library_size(cfg):
    size = _required(cfg, "avatar_map.size", list,
                     rule=lambda pair: len(pair) == 2 and all(type(side) is int and side > 0 for side in pair))
    return tuple(size)


def anchor_match_min(cfg):
    if _unset(cfg, "avatar_map.anchor_match_min"):
        return None
    return float(require(cfg, "avatar_map.anchor_match_min", (int, float), rule=lambda bar: 0 <= bar <= 1))


def private_sets(cfg):
    if _unset(cfg, "avatar_map.private_sets"):
        return False
    return require(cfg, "avatar_map.private_sets", bool)


# --- paths: a plain folder name for skin and set, a relative file that stays inside the library ---

def _plain(name, what):
    if not isinstance(name, str) or not _PLAIN_NAME.match(name) or name in (".", ".."):
        raise ManifestError(f"{what} {name!r} is not a plain folder name")
    return name


def _inside_library(folder, text, owner, library_root):
    """A manifest path is relative to its set folder and judged from its text first by the package's one path
    rule (``local_pictures.relative_file_text``). Only then is it resolved, following links and junctions, and
    checked again to still sit inside the library where it really leads."""
    def refuse(why):
        return ManifestError(f"{owner}: file {text!r} must stay inside avatar_map.library_dir ({why})")
    if not isinstance(text, str):
        raise refuse("not a file name")
    try:
        candidate = relative_file_text(text, str(folder), use="played")
    except PictureRefused as exc:
        raise refuse(exc) from None
    resolved = Path(candidate).resolve()
    if not within_folder(str(resolved), str(library_root)):
        raise refuse(f"it leads to {resolved}")
    return resolved


def _field(record, key, owner, kind=None):
    if key not in record:
        raise ManifestError(f"{owner} has no {key}")
    value = record[key]
    if kind is not None and (type(value) is not kind):
        raise ManifestError(f"{owner}: {key} must be a {kind.__name__}")
    return value


def _anchor(anchor_id, record, folder, library_root):
    owner = f"anchor {anchor_id}"
    if not isinstance(record, dict):
        raise ManifestError(f"{owner} must be an object with name and still")
    name = _field(record, "name", owner, str)
    if not name.strip():
        raise ManifestError(f"{owner} has no name")
    return Anchor(anchor_id, name, _inside_library(folder, _field(record, "still", owner, str), owner, library_root))


def _segment(record, anchors, folder, library_root):
    if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not record["id"].strip():
        raise ManifestError("a segment has no id")
    owner = f"segment {record['id']}"
    name = _field(record, "name", owner, str)
    if not name.strip():
        raise ManifestError(f"{owner} has no name")
    kind = _field(record, "kind", owner, str)
    if kind not in KINDS:
        raise ManifestError(f"{owner}: kind {kind} is not one of {', '.join(KINDS)}")
    anchor_in, anchor_out = _field(record, "anchorIn", owner, str), _field(record, "anchorOut", owner, str)
    target_set = record.get("targetSet")
    if target_set is not None:
        if kind != "bridge":
            raise ManifestError(f"{owner}: targetSet is only for a bridge")
        if not isinstance(target_set, str) or not target_set.strip():
            raise ManifestError(f"{owner}: targetSet must be the other set's folder name")
        if anchor_in not in anchors:
            raise ManifestError(f"{owner}: anchorIn {anchor_in} is not an anchor of this set")
    else:
        for label, anchor_id in (("anchorIn", anchor_in), ("anchorOut", anchor_out)):
            if anchor_id not in anchors:
                raise ManifestError(f"{owner}: {label} {anchor_id} is not an anchor of this set")
    duration = _field(record, "durationMs", owner, int)
    state = _field(record, "state", owner, str)
    if state not in STATES:
        raise ManifestError(f"{owner}: state {state} is not one of {', '.join(STATES)}")
    if state in ("ready", "pending") and not MIN_MS <= duration <= MAX_MS:
        raise ManifestError(f"{owner}: durationMs must be {MIN_MS}-{MAX_MS}, not {duration}")
    loopable = _field(record, "loopable", owner, bool)
    if loopable and kind != "base":
        raise ManifestError(f"{owner}: only a base clip may loop")
    audio = _field(record, "audio", owner, str)
    if audio not in AUDIO:
        raise ManifestError(f"{owner}: audio {audio} is not muted or sfx")
    if kind == "base" and audio != "muted":
        raise ManifestError(f"{owner}: a base clip is always muted")
    tags = record.get("tags", {})
    if not isinstance(tags, dict):
        raise ManifestError(f"{owner}: tags must be an object")
    match = record.get("anchorMatch")
    if match is not None and not (isinstance(match, (int, float)) and not isinstance(match, bool)):
        raise ManifestError(f"{owner}: anchorMatch must be a number")
    recipe = record.get("recipe", "")
    mouth_box = _mouth_box(record.get("mouthBox"), owner)
    if recipe is None:
        recipe = ""
    if not isinstance(recipe, str):
        raise ManifestError(f"{owner}: recipe must be text")
    file = _inside_library(folder, _field(record, "file", owner, str), owner, library_root)
    try:
        gone = not file.is_file()
    except FileNotFoundError:
        gone = True
    if state in ("ready", "pending") and gone:
        state = "missing"
    return Segment(record["id"], name, kind, anchor_in, anchor_out, file, duration, loopable, audio, tags, state,
                   None if match is None else float(match), target_set, recipe, mouth_box)


def _read_json(path, what):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ManifestError(f"{what} is missing: {path} (check avatar_map.library_dir)") from None
    except ValueError as exc:
        raise ManifestError(f"{what} is not valid JSON: {path} ({exc})") from None
    if not isinstance(data, dict):
        raise ManifestError(f"{what} must be a JSON object: {path}")
    return data


def _mouth_box(value, owner):
    """One {x,y,w,h} box in source pixels, or None. YuNet never runs here."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ManifestError(f"{owner}: mouthBox must be an object with x, y, w, h")
    try:
        box = {key: float(value[key]) for key in ("x", "y", "w", "h")}
    except (KeyError, TypeError, ValueError) as error:
        raise ManifestError(f"{owner}: mouthBox must be x, y, w, h numbers") from error
    if box["w"] <= 0 or box["h"] <= 0:
        raise ManifestError(f"{owner}: mouthBox w and h must be above zero")
    return box


def _mouth_cache(folder):
    """Optional mouth.json next to the manifest: {clipId: {x,y,w,h}}. Off-call cache only."""
    path = Path(folder) / "mouth.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ManifestError(f"mouth.json next to {folder.name}: {error}") from error
    if not isinstance(data, dict):
        raise ManifestError(f"mouth.json next to {folder.name} must be an object of clip id to mouthBox")
    return {clip_id: _mouth_box(box, f"mouth.json {clip_id}") for clip_id, box in data.items()
            if isinstance(clip_id, str)}


def load_set(root, skin, set_id):
    library_root = Path(root).resolve()
    folder = Path(root) / _plain(skin, "skin") / _plain(set_id, "set")
    data = _read_json(folder / "manifest.json", f"the manifest of set {set_id}")
    owner = f"set {set_id}"
    schema = data.get("schema")
    if schema != SCHEMA:
        raise ManifestError(f"{owner}: schema {schema} is not {SCHEMA}")
    if data.get("sceneSet") != set_id:
        raise ManifestError(f"{owner}: manifest names sceneSet {data.get('sceneSet')!r}, not its own folder")
    fps = _field(data, "fps", owner, int)
    size = _field(data, "size", owner, list)
    if len(size) != 2 or not all(type(side) is int and side > 0 for side in size):
        raise ManifestError(f"{owner}: size must be [width, height]")
    raw_anchors = _field(data, "anchors", owner, dict)
    anchors = {anchor_id: _anchor(anchor_id, record, folder, library_root)
               for anchor_id, record in raw_anchors.items()}
    primary = _field(data, "primaryAnchor", owner, str)
    if primary not in anchors:
        raise ManifestError(f"{owner}: primaryAnchor {primary} is not an anchor of this set")
    segments = {}
    for record in _field(data, "segments", owner, list):
        segment = _segment(record, anchors, folder, library_root)
        if segment.id in segments:
            raise ManifestError(f"{owner}: segment {segment.id} is listed twice")
        segments[segment.id] = segment
    for clip_id, box in _mouth_cache(folder).items():
        if clip_id in segments:
            segments[clip_id].mouth_box = box
    never = set()
    for pair in data.get("never", []):
        if not (isinstance(pair, list) and len(pair) == 2 and all(item in segments for item in pair)):
            raise ManifestError(f"{owner}: never entry {pair!r} must name two segments of this set")
        never.add(tuple(pair))
    weights = data.get("weights", {})
    if not isinstance(weights, dict) or not all(
            key in segments and type(value) is int and value > 0 for key, value in weights.items()):
        raise ManifestError(f"{owner}: weights must map segment ids to whole numbers above zero")
    private = data.get("private", False)
    if type(private) is not bool:
        raise ManifestError(f"{owner}: private must be true or false")
    name = data.get("name", set_id)
    if not isinstance(name, str) or not name.strip():
        raise ManifestError(f"{owner}: name must be words")
    return SceneSet(set_id, skin, folder, name, private, fps, tuple(size), anchors, primary, segments, never, weights)


def edges(scene):
    """Every allowed join: clip a may be followed by clip b when b starts where a ends, both are ready, and the
    manifest does not forbid the pair."""
    ready = [segment for segment in scene.segments.values() if segment.state == "ready"]
    return [(a.id, b.id) for a in ready for b in ready
            if a.anchor_out == b.anchor_in and (a.id, b.id) not in scene.never]


def load_library(root, skin, problems=None):
    """Every set the index names. With ``problems`` (a dict), a set that cannot be read is recorded there by name
    and left out instead of taking the whole library down; without it the first bad set raises."""
    folder = Path(root) / _plain(skin, "skin")
    data = _read_json(folder / "library.json", f"the {skin} library index library.json")
    if data.get("schema") != LIBRARY_SCHEMA:
        raise ManifestError(f"library.json: schema {data.get('schema')} is not {LIBRARY_SCHEMA}")
    names = data.get("sceneSets")
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ManifestError("library.json: sceneSets must be a list of set names")
    sets = {}
    for name in names:
        try:
            sets[name] = load_set(root, skin, name)
        except ManifestError as exc:
            if problems is None:
                raise
            problems[name] = str(exc)
    return Library(skin, folder, sets)


def visible_sets(library, show_private):
    """The sets she may see and plan through, in name order; private ones only when avatar_map.private_sets is on."""
    return [scene for _, scene in sorted(library.sets.items()) if show_private or not scene.private]
