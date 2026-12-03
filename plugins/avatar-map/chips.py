"""Live-call chips. A ready keyword plays. A new one shows its price, then renders once into the save popup.

The price comes from the measured spark table copied inside this plugin with force_media_core.
The host never imports a sibling package, so this quote does not import scene_builder. A model
and length that table does not name is "not measured", never a made-up number. The renderer is
called only after that line was shown, and only once for a move that does not already have a file.
A second caller that arrives while that render is still in flight waits and does not render again.
"""
import json
import re
import threading
from pathlib import Path

from . import recipe
from .commands import BANKED, HOLD_ON, match_clip
from .force_media_core import styles
from .force_media_core.measured_spark import MEASURED_SPARK
from .recipe import line as recipe_line
from .routes import RouteRefused
from .durations import seconds_for

NOT_MEASURED = "not measured"
# A new take's length is avatar_map.durations.spark, read when it is quoted or rendered.
# The manifest stores milliseconds. There is no code default.
_render_lock = threading.Lock()
_rendering = {}
_waiting = {}


def quote_move(model, seconds):
    """One measured spark, or not measured. Never a number that is not in the table."""
    from .recipe import LORAS
    mix = tuple(LORAS)
    hits = [spark for (named, length, fingerprint), spark in MEASURED_SPARK.items()
            if named == model and length == seconds and fingerprint == mix]
    if len(hits) != 1:
        return {"measured": False, "spark": None, "line": NOT_MEASURED, "model": model, "seconds": seconds}
    return {"measured": True, "spark": hits[0], "line": f"{hits[0]} spark",
            "model": model, "seconds": seconds}


def list_chips(segments, pose, outfit):
    """One chip per banked phrase, plus a ready chip for a saved keyword the bank does not name."""
    rows = list(segments)
    chips = []
    seen = set()
    for phrase, _aliases in BANKED:
        chips.append(_chip(phrase, rows, pose, outfit))
        seen.add(phrase.casefold())
    for segment in rows:
        if segment.state != "ready":
            continue
        for word in _keywords(segment):
            if word.casefold() in seen:
                continue
            hit = match_clip(rows, word, pose, outfit)
            if hit is None or hit.id != segment.id:
                continue
            chips.append(_ready(word, hit))
            seen.add(word.casefold())
    return {"chips": chips, "delivered": _delivered(rows)}


def render_new_move(*, words, pose, outfit, segments, shown, cfg, set_dir, still, renderer, aspect, style_reader=None):
    """Play a ready match with no render. Otherwise quote, refuse a hidden price, then render once."""
    phrase = _words(words)
    if not isinstance(pose, str) or not pose.strip():
        raise RouteRefused("the call has not named a pose")
    rows = list(segments)
    hit = match_clip(rows, phrase, pose.strip(), outfit)
    if hit is not None and hit.state == "ready":
        return {"kind": "ready", "segment": hit.id, "file": str(hit.file), "renders": 0}
    seconds = seconds_for(cfg if isinstance(cfg, dict) else {}, "spark")
    quote = quote_move(recipe.MODEL, seconds)
    if shown != quote["line"]:
        raise RouteRefused("show the price before the render starts")
    reader = style_reader or styles.load_active
    style, record = reader(cfg if isinstance(cfg, dict) else {})
    prompt = f"she does what he asked: {phrase}"
    if style is not None:
        try:
            styled, _negative = styles.apply_style(
                prompt, style, {"supports_negative_prompt": False}, kind="video", variant="call")
        except styles.StyleRefused as exc:
            raise RouteRefused(str(exc)) from exc
        prompt = styled
    if still is None or not Path(still).is_file():
        raise RouteRefused("the pose has no still")
    key, done, mine = _claim_phrase(set_dir, phrase)
    if not mine:
        try:
            done.wait()
        finally:
            _drop_waiter(key)
        already = _pending_file(set_dir, phrase)
        if already is None:
            raise RouteRefused("that move was already rendering and left no clip")
        return {"kind": "new", "rendered": False, "renders": 0, "row": already, "quote": quote, "style": record}
    try:
        already = _pending_file(set_dir, phrase)
        if already is not None:
            return {"kind": "new", "rendered": False, "renders": 0, "row": already, "quote": quote, "style": record}
        segment_id = _id_for(phrase, _ids(set_dir))
        relative = f"segments/{segment_id}.mp4"
        dest = Path(set_dir) / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        renderer(prompt, dest, Path(still), aspect)
        if not dest.is_file() or dest.stat().st_size == 0:
            raise RouteRefused(f"{segment_id}: the render wrote no clip")
        row = _land(set_dir, segment_id, phrase, pose.strip(), relative, prompt, record, seconds)
        return {"kind": "new", "rendered": True, "renders": 1, "row": row, "quote": quote, "style": record,
                "hold": f"{HOLD_ON} · {quote['line']}"}
    finally:
        _finish_phrase(key, done)


def live_renderer(config_reader, profile_home, read_secret, child_env):
    """The host's spend: one generate_segment call. Style was already checked; make_video applies it once."""
    def render(prompt, dest, still, aspect):
        from .build import generate_segment
        import shutil
        cfg = config_reader() or {}
        clip = generate_segment(cfg, profile_home, read_secret, child_env,
                                prompt=prompt, image_url=str(still),
                                duration_s=seconds_for(cfg, "spark"), aspect=aspect)
        path = clip.get("path") if isinstance(clip, dict) else None
        if not path or not Path(path).is_file():
            raise RouteRefused("the render returned no clip")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        return dest
    return render


def _phrase_key(set_dir, phrase):
    return (str(Path(set_dir).resolve()), phrase.casefold())


def _claim_phrase(set_dir, phrase):
    """One in-flight render per phrase. A second caller gets the holder's event and does not render."""
    key = _phrase_key(set_dir, phrase)
    with _render_lock:
        holder = _rendering.get(key)
        if holder is not None:
            _waiting[key] = _waiting.get(key, 0) + 1
            return key, holder, False
        done = threading.Event()
        _rendering[key] = done
        return key, done, True


def _finish_phrase(key, done):
    with _render_lock:
        if _rendering.get(key) is done:
            _rendering.pop(key, None)
    done.set()


def _drop_waiter(key):
    with _render_lock:
        left = _waiting.get(key, 0) - 1
        if left > 0:
            _waiting[key] = left
        else:
            _waiting.pop(key, None)


def _chip(phrase, segments, pose, outfit):
    hit = match_clip(segments, phrase, pose, outfit) if pose else None
    if hit is not None and hit.state == "ready":
        return _ready(phrase, hit)
    return {"words": phrase, "kind": "new", "segmentId": None, "file": None}


def _ready(phrase, segment):
    return {"words": phrase, "kind": "ready", "segmentId": segment.id, "file": str(segment.file),
            "name": segment.name}


def _keywords(segment):
    tags = segment.tags if isinstance(segment.tags, dict) else {}
    return [item.strip() for item in (tags.get("keywords") or []) if isinstance(item, str) and item.strip()]


def _delivered(segments):
    found = []
    for segment in segments:
        tags = segment.tags if isinstance(segment.tags, dict) else {}
        if segment.state == "pending" and segment.file and tags.get("source") == "make_move":
            found.append({"id": segment.id, "name": segment.name, "state": "pending",
                          "file": str(segment.file), "recipe": segment.recipe or "",
                          "tags": tags})
    return found


def _words(words):
    if not isinstance(words, str) or not words.strip():
        raise RouteRefused("give the words for the new move")
    return words.strip()


def _ids(set_dir):
    path = Path(set_dir) / "manifest.json"
    if not path.is_file():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    return {row.get("id") for row in data.get("segments") or [] if isinstance(row, dict)}


def _id_for(words, existing):
    slug = re.sub(r"[^a-z0-9]+", "-", words.casefold()).strip("-") or "move"
    number = 1
    while f"made-{slug}-{number:02d}" in existing:
        number += 1
    return f"made-{slug}-{number:02d}"


def _pending_file(set_dir, phrase):
    path = Path(set_dir) / "manifest.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    for row in data.get("segments") or []:
        if not isinstance(row, dict) or row.get("state") != "pending":
            continue
        tags = row.get("tags") if isinstance(row.get("tags"), dict) else {}
        if tags.get("source") != "make_move" or tags.get("words", "").casefold() != phrase.casefold():
            continue
        clip = Path(set_dir) / row.get("file", "")
        if clip.is_file() and clip.stat().st_size > 0:
            return row
    return None


def _land(set_dir, segment_id, phrase, pose, relative, prompt, style_record, duration_s):
    path = Path(set_dir) / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("segments")
    if not isinstance(rows, list):
        raise RouteRefused(f"{path.name}: segments must be a list")
    row = {
        "id": segment_id,
        "name": phrase,
        "kind": "spark",
        "anchorIn": pose,
        "anchorOut": pose,
        "file": relative,
        "durationMs": duration_s * 1000,
        "loopable": False,
        "audio": "muted",
        "tags": {"keywords": [phrase], "source": "make_move", "words": phrase},
        "source": {"method": "make_move"},
        "state": "pending",
        "recipe": recipe_line(),
        "prompt": prompt,
        "style": style_record,
    }
    rows.append(row)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return row
