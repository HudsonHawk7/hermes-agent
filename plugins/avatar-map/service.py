"""What her moves tools do, with no Hermes in it: the profile config comes in through a reader, the cue goes out
through a broadcaster, the answer comes back through the op store. Every result is a dict with ``ok`` and a
plain-words ``context`` line (the first line of the chat card), and ``error`` when it is not ok. A tool never says
"played" unless the call screen answered its cue by op id, in time, with ``ok: true`` and what it queued."""
import contextlib
import io
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from .force_media_core.settings import SettingsError
from .manifest import ManifestError
from .manifest import anchor_match_min
from .library_kind import is_test_library
from .manifest import library_dir
from .manifest import library_skin
from .manifest import load_library
from .manifest import private_sets
from .normalize import NormalizeError
from .normalize import probe
from .ops import is_lock
from .routes import RouteRefused
from .look import LookRefused
from .look import looks as list_looks
from .look import pick_look as persist_look
from .look import read_picked
from .look import same_set_on_look
from .packs import PackError
from .packs import add_still
from .packs import list_packs
from .packs import make_pack
from .packs import pick_anchor
from .routes import load_routes
from .routes import rejected_sentence
from .routes import save_routes
from . import commands
from .routes import validate
from .routes import visible_scene
from . import review as clip_review
from .routes import visible_sets

PLUGIN_ID = "avatar-map"
ACK_BUDGET_S = 8
OFF = "Avatar map: off — set avatar_map.library_dir in Settings ▸ Plugins ▸ Avatar map"
NOT_OPEN = "Couldn't play: the call screen isn't open · open it with the Call button, then try again"
BUSY = "the call state file is busy, try again"
WHENS = ("after_current", "now")
ROUTE_ID_HEX = 16
ROUTE_ID_DRAWS = 5
# The call screen reports every 5 s; a report older than this reads as closed (a dead renderer never says so).
STALE_AFTER_S = 15


def is_open(state, now=None):
    if not isinstance(state, dict) or state.get("open") is not True:
        return False
    at = state.get("at")
    return isinstance(at, (int, float)) and (time.time() if now is None else now) - at <= STALE_AFTER_S


class NoAnswer(RuntimeError):
    """The call screen did not answer the cue before its deadline."""


# Every avatar_map key, as the Settings page shows it: label in plain words, its shape, and the sentence a wrong
# value gets. Null is "not set", which for every key means off; nothing is ever filled in.
SETTINGS = (
    ("avatar_map.library_dir", "Where her clips live", "path", "avatar_map.library_dir must be a full path"),
    ("avatar_map.fps", "Frames per second for the whole library", "number", "avatar_map.fps must be a whole number 1-120"),
    ("avatar_map.size", "Clip size (width × height)", "size", "avatar_map.size must be two whole numbers, width and height"),
    ("avatar_map.anchor_match_min", "How closely a clip's last picture must match the pose", "fraction",
     "avatar_map.anchor_match_min must be a number from 0 to 1"),
    ("avatar_map.private_sets", "Show her private sets", "bool", "avatar_map.private_sets must be true or false"),
    ("avatar_map.thinking_spark", "One small move while she is thinking", "bool",
     "avatar_map.thinking_spark must be true or false"),
    ("avatar_map.self_view", "Show your camera on the call", "bool", "avatar_map.self_view must be true or false"),
    ("avatar_map.live_lipsync", "Move her mouth while she speaks", "bool",
     "avatar_map.live_lipsync must be true or false"),
)


def _setting_ok(kind, value):
    if kind == "path":
        return isinstance(value, str) and os.path.isabs(value.strip())
    if kind == "number":
        return type(value) is int and 1 <= value <= 120
    if kind == "size":
        return isinstance(value, list) and len(value) == 2 and all(type(side) is int and side > 0 for side in value)
    if kind == "fraction":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1
    return type(value) is bool


def _config_text(value):
    """The text `hermes config set` parses back to the same type (install.py _as_text, kept in step)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return json.dumps(value)
    return str(value)


# redirect_stdout / redirect_stderr swap the process-wide streams, and the plugin host answers requests on threads:
# one writer call at a time, so a parallel request can never print into another's captured reason
_WRITE_LOCK = threading.Lock()


def _write_through(key, writer, *args):
    """Hermes's config writers are CLI code: a refusal prints its reason to stderr and calls ``sys.exit(1)``, and an
    unreadable config.yaml raises RuntimeError (``_refuse_overwrite``) — either would end the plugin host's request
    instead of answering it. The reason becomes the answer."""
    stderr, stdout = io.StringIO(), io.StringIO()
    try:
        with _WRITE_LOCK, contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
            writer(*args)
    except SystemExit:
        reason = stderr.getvalue().strip() or stdout.getvalue().strip() or "Hermes refused the write without saying why"
        raise RouteRefused(f"{key} was not written: {reason.lstrip('✗ ').strip()}") from None
    except (RuntimeError, OSError) as exc:
        raise RouteRefused(f"{key} was not written: {exc}") from None


def _seconds(ms):
    return f"{ms / 1000:.1f} s"


def _skipped(scene, rejected):
    """The plan's rejected clips, each tagged ``missing`` when the file is genuinely off disk. The call screen
    classifies by that flag, never by matching the English ``reason``, so rewording the reason cannot silently turn
    a missing-file error pill into a warning (or the other way round)."""
    out = []
    for item in rejected or []:
        segment = scene.segments.get(item["id"]) if isinstance(item.get("id"), str) else None
        out.append({"id": item["id"], "reason": item["reason"],
                    "missing": segment is not None and segment.state == "missing"})
    return out


class MovesService:
    def __init__(self, config_reader, store, broadcast, ack_budget_s=ACK_BUDGET_S, settings_writer=None,
                 settings_unsetter=None, profile=None, profile_note=None, clip_renderer=None, store_path=None):
        """``store`` is an OpStore, or a callable that makes one on first real use, so the feature leaves no file
        behind while it is off. ``settings_writer(key, text)`` and ``settings_unsetter(key)`` are Hermes's own
        config writers when the Settings page may write; without them the page is read-only."""
        self.config_reader, self.broadcast, self.ack_budget_s = config_reader, broadcast, ack_budget_s
        self._store, self._store_factory = (None, store) if callable(store) else (store, None)
        if store_path is not None:
            self._store_path = Path(store_path)
        elif self._store is not None and getattr(self._store, "path", None) is not None:
            self._store_path = Path(self._store.path)
        else:
            self._store_path = None
        self._audio = {}
        self.settings_writer, self.settings_unsetter, self.profile = settings_writer, settings_unsetter, profile
        self.profile_note = profile_note
        self.clip_renderer = clip_renderer

    # --- the Settings page's door ---

    def _setting_value(self, key):
        value = self._config()
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        return value

    def settings(self):
        rows = []
        for key, label, kind, _ in SETTINGS:
            value = self._setting_value(key)
            rows.append({"key": key, "label": label, "type": kind, "value": value, "set": value is not None})
        writable = self.settings_writer is not None and self.settings_unsetter is not None
        return {"ok": True, "profile": self.profile, "profileNote": self.profile_note, "writable": writable, "settings": rows}

    def save_settings(self, values):
        """Checks every value first, then writes them all through Hermes's own writer; null unsets the key (nothing
        to do when it was never set). A write that fails half-way is rolled back through the same writers, so the
        file is either all of the change or none of it."""
        if not isinstance(values, dict):
            raise RouteRefused("values must be an object of key: value")
        if self.settings_writer is None or self.settings_unsetter is None:
            raise RouteRefused("this profile's settings cannot be written from here")
        known = {key: (kind, why) for key, _, kind, why in SETTINGS}
        for key, value in values.items():
            if key not in known:
                raise RouteRefused(f"{key} is not an avatar map setting")
            kind, why = known[key]
            if value is not None and not _setting_ok(kind, value):
                raise RouteRefused(why)
        before = {key: self._setting_value(key) for key in values}
        written, unset, skipped, done = [], [], [], []
        try:
            for key, value in values.items():
                if value is None:
                    if before[key] is None:
                        skipped.append(key)
                        continue
                    _write_through(key, self.settings_unsetter, key)
                    unset.append(key)
                else:
                    _write_through(key, self.settings_writer, key,
                                   _config_text(value.strip() if isinstance(value, str) else value))
                    written.append(key)
                done.append(key)
        except RouteRefused as exc:
            raise RouteRefused(f"{exc}{self._roll_back(done, before)}") from None
        return {"ok": True, "written": written, "unset": unset, "skipped": skipped}

    def _roll_back(self, done, before):
        """Puts back every key written before the failure, newest first; names what it could not put back."""
        restored, stuck = [], []
        for key in reversed(done):
            try:
                if before[key] is None:
                    _write_through(key, self.settings_unsetter, key)
                else:
                    _write_through(key, self.settings_writer, key, _config_text(before[key]))
                restored.append(key)
            except RouteRefused as exc:
                stuck.append(f"{key} ({exc})")
        note = f"; {', '.join(restored)} {'was' if len(restored) == 1 else 'were'} put back" if restored else ""
        if stuck:
            note += f"; could not put back {', '.join(stuck)}"
        return note

    @property
    def store(self):
        if self._store is None:
            self._store = self._store_factory()
        return self._store

    def _picked_look(self):
        """Last pick, or None. Never creates ops.db just to find out nobody picked."""
        if self._store is not None:
            return read_picked(self._store)
        if self._store_path is None or not self._store_path.is_file():
            return None
        return read_picked(self.store)

    # --- the library, as she may see it ---

    def _config(self):
        return self.config_reader() or {}

    def _library(self, look=None):
        """The library plus the sets that could not be read (named, never silently dropped)."""
        problems = {}
        root = library_dir(self._config())
        if isinstance(look, str) and look.strip():
            skin = look.strip()
        else:
            skin = self._picked_look() or library_skin(self._config())
        library = load_library(root, skin, problems=problems)
        return library, problems

    def _show_private(self):
        return private_sets(self._config())

    def _state(self):
        return self.store.state() or {}

    def _scene(self, library, requested):
        """The set a tool works in: the one asked for, else the one the player reports, else her home set, the
        first visible set in library.json's own order (the GM's order, not the alphabet)."""
        set_id = requested or self._state().get("sceneSet")
        if not set_id:
            show_private = self._show_private()
            home = next((scene for scene in library.sets.values() if show_private or not scene.private), None)
            if home is None:
                raise RouteRefused("no set is ready in the call library")
            set_id = home.id
        if not isinstance(set_id, str):
            raise RouteRefused("sceneSet must be a set name")
        return visible_scene(library, set_id, self._show_private())

    def _pose(self, scene):
        """The pose the next route must start on: where the PLAYING clip ends (play_moves replaces the queue after
        the current clip, so the queue tail is never it); the screen's reported pose when the playing clip is not
        one of this set's (a bridge from another set), else the primary pose."""
        state = self._state()
        playing = scene.segments.get(state.get("playing")) if isinstance(state.get("playing"), str) else None
        if playing is not None and playing.anchor_out in scene.anchors:
            return playing.anchor_out
        pose = state.get("pose")
        return pose if pose in scene.anchors else scene.primary_anchor

    def _outfit(self):
        """The outfit the call screen reported. Absent means the call has not named one, never a guessed outfit."""
        outfit = self._state().get("outfit")
        return outfit.strip() if isinstance(outfit, str) and outfit.strip() else None

    def _has_audio(self, segment):
        """Probed once per file version; a changed file replaces its entry, a gone file raises FileNotFoundError."""
        key = str(segment.file)
        stamp = segment.file.stat().st_mtime_ns
        cached = self._audio.get(key)
        if cached is None or cached[0] != stamp:
            self._audio[key] = (stamp, probe(segment.file).has_audio)
        return self._audio[key][1]

    # --- the one shape every answer has ---

    @staticmethod
    def _refused(verb, message):
        """One sentence serves as both: the error she acts on and the context line the card shows."""
        line = f"Couldn't {verb}: {message}"
        return {"ok": False, "error": line, "context": line}

    def _guarded(self, verb, args, body):
        if not isinstance(args, dict):
            return self._refused(verb, "arguments must be an object")
        try:
            return body(args)
        except SettingsError as exc:
            return {"ok": False, "error": str(exc), "context": OFF}
        except NoAnswer as exc:
            return {"ok": False, "error": str(exc),
                    "context": NOT_OPEN if verb == "play" else f"Couldn't {verb}: {exc}"}
        except sqlite3.Error as exc:
            if is_lock(exc):
                return self._refused(verb, BUSY)
            return self._refused(verb, f"the call state file is damaged: {exc}")
        except (ManifestError, RouteRefused, NormalizeError) as exc:
            return self._refused(verb, str(exc))

    # --- moves_status ---

    def status(self, args=None):
        return self._guarded("read the status", args or {}, self._status)

    def _status(self, args):
        """The player's last report, passed through only where it resolves inside the sets she may see: a set
        that is private while avatar_map.private_sets is off leaves no id behind."""
        library, problems = self._library()
        state = self._state()
        shown = visible_sets(library, self._show_private())
        shown_ids = {scene.id for scene in shown}
        summary = {"sceneSets": [scene.id for scene in shown],
                   "segments": sum(1 for scene in shown for segment in scene.segments.values()
                                   if segment.state == "ready"),
                   "problems": problems}
        reported_set = state.get("sceneSet")
        set_hidden = reported_set is not None and reported_set not in shown_ids
        visible_clips = {segment.id: (scene, segment) for scene in shown for segment in scene.segments.values()}

        def known(clip_id):
            return not set_hidden and clip_id in visible_clips

        playing = None
        if known(state.get("playing")):
            segment = visible_clips[state["playing"]][1]
            playing = {"id": segment.id, "name": segment.name, "kind": segment.kind,
                       "remainingMs": state.get("remainingMs")}
        queue = [clip_id for clip_id in (state.get("queue") or []) if known(clip_id)]
        base = state.get("base") if known(state.get("base")) else None
        open_ = is_open(state)
        context = ("The call screen is not open" if not open_ else
                   f"On the call · playing {playing['name'] if playing else 'nothing'} · {len(queue)} queued")
        return {"ok": True, "open": open_, "skin": library.skin, "sceneSet": None if set_hidden else reported_set,
                "playing": playing, "queue": queue, "base": base, "pose": state.get("pose"), "library": summary,
                "lastError": None if set_hidden else state.get("lastError"), "context": context}

    # --- moves_library ---

    def library(self, args=None):
        return self._guarded("list her moves", args or {}, self._library_answer)

    def _library_answer(self, args):
        library, problems = self._library()
        wanted = args.get("sceneSet")
        scenes = [self._scene(library, wanted)] if wanted else visible_sets(library, self._show_private())
        sets = [{"id": scene.id, "name": scene.name, "private": scene.private,
                 "anchors": {anchor_id: anchor.name for anchor_id, anchor in scene.anchors.items()}}
                for scene in scenes]
        segments, clip_problems = [], {}
        for scene in scenes:
            for segment in scene.segments.values():
                if segment.state == "missing":
                    clip_problems[segment.id] = f"the clip file is gone: {segment.file.name}"
                    continue
                if segment.state == "pending":
                    segments.append({"id": segment.id, "name": segment.name, "kind": segment.kind,
                                     "sceneSet": scene.id, "state": "pending",
                                     "reason": "waiting for the GM"})
                    continue
                if segment.state != "ready":
                    continue
                try:
                    has_audio = self._has_audio(segment)
                except FileNotFoundError:
                    self._audio.pop(str(segment.file), None)
                    clip_problems[segment.id] = f"the clip file is gone: {segment.file.name}"
                    continue
                if segment.kind != "base":
                    gap = clip_review.feel_gap(segment.tags)
                    if gap:
                        clip_problems[segment.id] = gap
                segments.append({"id": segment.id, "name": segment.name, "kind": segment.kind,
                                 "sceneSet": scene.id, "state": "ready",
                                 "anchorIn": segment.anchor_in, "anchorOut": segment.anchor_out,
                                 "durationMs": segment.duration_ms, "tags": segment.tags, "has_audio": has_audio})
        if scenes:
            names = " and ".join(scene.name for scene in scenes)
            context = f"{len(segments)} clips ready in {names}"
        else:
            context = "No set is ready in the call library"
        if problems:
            context += f" · {len(problems)} set{'s' if len(problems) > 1 else ''} could not be read: " \
                       + ", ".join(sorted(problems))
        waiting = sum(1 for row in segments if row.get("state") == "pending")
        if waiting:
            context += f" · {waiting} waiting for the GM"
        if clip_problems:
            context += f" · {len(clip_problems)} clip problem{'s' if len(clip_problems) > 1 else ''}"
        return {"ok": True, "sceneSets": sets, "segments": segments, "problems": problems,
                "clipProblems": clip_problems, "context": context}

    # --- plan_moves ---

    def plan(self, args):
        return self._guarded("plan", args, self._plan)

    def _by_intent(self, scene, intent, pose):
        """Concrete clips for a feeling: ready clips that start where she is, filtered by kind, emotion, energy
        and keywords, one after another so each starts where the one before it ends."""
        if not isinstance(intent, dict):
            raise RouteRefused("intent must be an object")
        count = intent.get("count", 1)
        if type(count) is not int or count < 1:
            raise RouteRefused("intent.count must be a whole number above zero")
        keywords = set(intent.get("keywords") or [])
        outfit = self._outfit()
        chosen, current = [], pose
        for _ in range(count):
            candidates = [segment for segment in sorted(scene.segments.values(), key=lambda item: item.id)
                          if segment.state == "ready" and segment.anchor_in == current and segment.kind != "base"
                          and segment.id not in chosen
                          and (not intent.get("kind") or segment.kind == intent["kind"])
                          and (not intent.get("emotion") or segment.tags.get("emotion") == intent["emotion"])
                          and (not intent.get("energy") or segment.tags.get("energy") == intent["energy"])
                          and commands.keyword_hit(keywords, segment.tags.get("keywords") or [])
                          and commands.outfit_ok(segment.tags, outfit)]
            if not candidates:
                break
            chosen.append(candidates[0].id)
            current = candidates[0].anchor_out
        if not chosen:
            raise RouteRefused(f"no ready clip matches that intent from the {scene.anchors[pose].name} pose")
        return chosen

    def _keep_plan(self, record):
        """A fresh route id, drawn again (at most ROUTE_ID_DRAWS times) only when the id itself collided; any other
        refusal from the file is reported as it is."""
        for _ in range(ROUTE_ID_DRAWS):
            route_id = "r-" + secrets.token_hex(ROUTE_ID_HEX // 2)
            try:
                self.store.save_plan(route_id, record)
            except sqlite3.IntegrityError as exc:
                if "plans.route_id" in str(exc):
                    continue
                raise RouteRefused(f"the call state file refused the plan: {exc}") from None
            return route_id
        raise RouteRefused(f"no free route id after {ROUTE_ID_DRAWS} draws; try again")

    def _plan(self, args):
        library, _ = self._library()
        requested_set = args.get("sceneSet")
        scene = self._scene(library, requested_set)
        if "segments" in args:
            segments = args["segments"]
            if not isinstance(segments, list):
                raise RouteRefused("segments must be a list of clip ids")
        elif "intent" in args:
            pose = self._pose(scene)
            segments = self._by_intent(scene, args["intent"], pose)
        else:
            raise RouteRefused("give segments or an intent")
        # A named clip on another visible set (the pending desk row while home is current)
        # is not "unknown". A named sceneSet is a claim: do not hunt when they already picked.
        if (not requested_set and isinstance(segments, list) and segments
                and not all(sid in scene.segments for sid in segments)):
            matches = [other for other in library.sets.values()
                       if other.id != scene.id and all(sid in other.segments for sid in segments)]
            if len(matches) == 1:
                scene = matches[0]
        pose = self._pose(scene)
        result = validate(scene, segments, pose)
        if not result["ok"]:
            return self._refused("plan", result["error"])
        route_id = self._keep_plan({"sceneSet": scene.id, "route": result["route"], "pose": pose})
        names = " → ".join(scene.segments[segment_id].name for segment_id in result["route"])
        context = f"Planned: {names} · {_seconds(result['totalMs'])}"
        if result["rejected"]:
            context += f" · {len(result['rejected'])} skipped"
        return {"ok": True, "routeId": route_id, "sceneSet": scene.id, "route": result["route"],
                "appendedBase": result["appendedBase"], "rejected": result["rejected"], "totalMs": result["totalMs"],
                "context": context}

    # --- the cue and its answer (never "played" without the ack) ---

    def _cue(self, action, payload):
        """Broadcasts the cue with its deadline and waits for the call screen's answer. Returns the answer only
        when it came in time and says ``ok: true``; no answer raises NoAnswer, a refusal raises RouteRefused with
        the screen's own reason."""
        expires_at = time.time() + self.ack_budget_s
        op_id = self.store.new_op(expires_at)
        self.broadcast(PLUGIN_ID, "cue", {"opId": op_id, "action": action, "expiresAt": expires_at, **payload})
        answer = self.store.wait(op_id, self.ack_budget_s)
        if answer is None:
            raise NoAnswer(f"The call view did not answer in {self.ack_budget_s:g} s. "
                           f"Open it from the composer's Call button.")
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            reason = answer.get("error") if isinstance(answer, dict) else None
            raise RouteRefused(f"the call screen refused: {reason or 'no reason given'}")
        state = dict(self._state(), open=True)
        for key in ("playing", "queue", "pose", "base", "sceneSet", "lastError"):
            if key in answer:
                state[key] = answer[key]
        self.store.set_state(state)
        return op_id, answer

    # --- play_moves ---

    def play(self, args):
        return self._guarded("play", args, self._play)

    def _play(self, args):
        library, _ = self._library()
        when = args.get("when", "after_current")
        if when not in WHENS:
            raise RouteRefused("when must be after_current or now")
        if "routeId" in args:
            planned = self.store.plan(args["routeId"]) if isinstance(args["routeId"], str) else None
            if planned is None:
                raise RouteRefused("that routeId was not planned (or has expired); plan again")
            route_id, set_id, route = args["routeId"], planned["sceneSet"], planned["route"]
            scene = visible_scene(library, set_id, self._show_private())
            skipped = []
            # never blind: the pose she is on now may not be the one the route was planned from
            check = validate(scene, route, self._pose(scene))
            if not check["ok"] or check["rejected"] or check["route"] != route:
                reasons = rejected_sentence(scene, check["rejected"]) or check.get("error") or "the route no longer fits"
                raise RouteRefused(f"the route was planned from another pose: {reasons}; plan again")
        elif "segments" in args:
            if not isinstance(args["segments"], list):
                raise RouteRefused("segments must be a list of clip ids")
            planned = self._plan({"segments": args["segments"], "sceneSet": args.get("sceneSet")})
            if not planned["ok"]:
                return self._refused("play", planned["error"])
            route_id, set_id, route = planned["routeId"], planned["sceneSet"], planned["route"]
            scene = visible_scene(library, set_id, self._show_private())
            skipped = _skipped(scene, planned.get("rejected"))
        else:
            raise RouteRefused("give a routeId or segments")
        # the skipped clips ride along: the screen names a missing one on the strip instead of only the chat
        op_id, answer = self._cue("play", {"route": route, "when": when, "sceneSet": scene.id,
                                          "skipped": skipped, "cut": "at the end of the current clip"})
        queued = answer.get("queued")
        if not isinstance(queued, list):
            raise RouteRefused("the call screen answered without saying what it queued")
        starts = answer.get("startsInMs")
        context = f"Played: {len(queued)} clips · starts in {_seconds(starts)} · confirmed by the call screen" \
            if isinstance(starts, (int, float)) else f"Played: {len(queued)} clips · confirmed by the call screen"
        if skipped:
            context += f" · {len(skipped)} skipped"
        return {"ok": True, "routeId": route_id, "queued": list(queued), "skipped": list(skipped), "startsInMs": starts,
                "confirmedBy": "player", "opId": op_id, "context": context}

    # --- back_to_rest ---

    def back_to_rest(self, args=None):
        return self._guarded("go back to rest", args or {}, self._back_to_rest)

    def _back_to_rest(self, args):
        library, _ = self._library()
        scene = self._scene(library, args.get("sceneSet"))
        op_id, answer = self._cue("return", {"reason": args.get("reason"), "sceneSet": scene.id})
        base = answer.get("base")
        if base is None:
            raise RouteRefused("the call screen answered without naming the rest clip")
        rest = scene.segments.get(base) if isinstance(base, str) else None
        if rest is None or rest.kind != "base":
            raise RouteRefused(f"the call screen named a rest clip this set does not have: {base}")
        return {"ok": True, "base": base, "inMs": answer.get("startsInMs"), "opId": op_id,
                "context": f"Back to rest after the current clip ({rest.name})"}

    # --- switch_scene ---

    def switch_scene(self, args):
        return self._guarded("switch the set", args, self._switch_scene)

    def _switch_scene(self, args):
        library, _ = self._library()
        target = visible_scene(library, args.get("sceneSet"), self._show_private())
        current = self._scene(library, None)
        pose = self._pose(current)
        bridges = [segment for segment in current.segments.values()
                   if segment.kind == "bridge" and segment.state == "ready" and segment.anchor_in == pose
                   and segment.anchor_out == target.primary_anchor]
        if not bridges:
            raise RouteRefused(f"No walk from {current.anchors[pose].name} to {target.name}; make one off the call")
        bridge = min(bridges, key=lambda segment: segment.id)
        op_id, answer = self._cue("play", {"route": [bridge.id], "when": "after_current", "sceneSet": target.id,
                                          "cut": "at the end of the current clip"})
        return {"ok": True, "via": bridge.id, "sceneSet": target.id, "opId": op_id,
                "context": f"Walking to {target.name} through {bridge.name}"}

    # --- the renderer's door: files, stills and the settings the player honours ---

    def looks(self):
        """The dropdown payload. Listing never writes a look."""
        root = library_dir(self._config())
        return {"ok": True, **list_looks(root, self._picked_look())}

    def pick_look(self, look, scene_set=None):
        """The only writer for the call's look. A mid-call switch names scene_set so a missing set is refused first."""
        root = library_dir(self._config())
        try:
            if scene_set:
                same_set_on_look(root, look, scene_set)
                return {"ok": True, "look": look, "sceneSet": scene_set, "pending": True}
            payload = persist_look(self.store, root, look)
        except LookRefused as exc:
            raise RouteRefused(str(exc)) from exc
        return {"ok": True, **payload}

    def packs(self, look=None):
        root = library_dir(self._config())
        return {"ok": True, "packs": list_packs(root, look)}

    def make_pack(self, look, name):
        try:
            return {"ok": True, "pack": make_pack(library_dir(self._config()), look, name)}
        except PackError as exc:
            raise RouteRefused(str(exc)) from exc

    def add_still(self, look, pack_id, src):
        try:
            return {"ok": True, "pack": add_still(library_dir(self._config()), look, pack_id, src)}
        except PackError as exc:
            raise RouteRefused(str(exc)) from exc

    def pick_anchor(self, look, pack_id, still_id, set_id):
        try:
            return pick_anchor(library_dir(self._config()), look, pack_id, still_id, set_id)
        except PackError as exc:
            raise RouteRefused(str(exc)) from exc

    def clips(self, set_id=None, look=None):
        """Everything the call screen needs to play one set, paths included (she never sees paths; her tools
        get ids and names). Every listed clip comes with its state so the strip can name a missing one."""
        library, problems = self._library(look)
        scene = self._scene(library, set_id)
        config = self._config()
        settings = {"self_view": bool(self._flag(config, "self_view")),
                    "thinking_spark": bool(self._flag(config, "thinking_spark")),
                    "live_lipsync": bool(self._flag(config, "live_lipsync"))}
        # an unreadable set may be a private one: while private sets are off it is counted, never named
        show_private = self._show_private()
        return {"ok": True, "fixture": is_test_library(library_dir(config)), "sceneSet": scene.id, "name": scene.name, "fps": scene.fps, "size": list(scene.size),
                "primaryAnchor": scene.primary_anchor,
                "anchors": {anchor_id: {"name": anchor.name, "still": str(anchor.still)}
                            for anchor_id, anchor in scene.anchors.items()},
                "segments": [{"id": segment.id, "name": segment.name, "kind": segment.kind,
                              "anchorIn": segment.anchor_in, "anchorOut": segment.anchor_out,
                              "durationMs": segment.duration_ms, "loopable": segment.loopable,
                              "audio": segment.audio, "tags": segment.tags, "file": str(segment.file),
                              "recipe": segment.recipe, "state": segment.state, "anchorMatch": segment.anchor_match,
                              **({"mouthBox": {k: segment.mouth_box[k] for k in ("x", "y", "w", "h")}} if segment.mouth_box else {})}
                             for segment in scene.segments.values()],
                "weights": scene.weights, "settings": settings, "anchorMatchMin": anchor_match_min(config),
                "problems": problems if show_private else {},
                "hiddenProblems": 0 if show_private else len(problems)}

    def state_posted(self, payload):
        """Stores the screen's report and answers with what may have changed under it: the flags the player
        honours and whether the set it reports is still one she may see. No reload, so the queue is kept."""
        self.store.set_state(payload)
        config = self._config()
        settings = {"self_view": bool(self._flag(config, "self_view")),
                    "thinking_spark": bool(self._flag(config, "thinking_spark")),
                    "live_lipsync": bool(self._flag(config, "live_lipsync"))}
        reported = payload.get("sceneSet") if isinstance(payload, dict) else None
        visible = True
        if reported:
            try:
                library, _ = self._library()
                visible = reported in {scene.id for scene in visible_sets(library, self._show_private())}
            except (SettingsError, ManifestError, OSError):
                visible = True
        return {"ok": True, "settings": settings, "setVisible": visible}

    @staticmethod
    def _flag(config, key):
        """An optional avatar_map boolean: null or absent is off, anything but true is off."""
        section = config.get("avatar_map") if isinstance(config, dict) else None
        return isinstance(section, dict) and section.get(key) is True

    # --- named routes, for the router ---

    def routes(self, set_id):
        library, _ = self._library()
        scene = visible_scene(library, set_id, self._show_private())
        return {"ok": True, "sceneSet": scene.id, "routes": load_routes(scene)}

    def save(self, set_id, named_routes):
        library, _ = self._library()
        scene = visible_scene(library, set_id, self._show_private())
        save_routes(scene, named_routes)
        return {"ok": True, "sceneSet": scene.id, "routes": load_routes(scene)}

    def review(self, action, set_id, segment_id, words=None):
        """Approve a pending clip, or set a built clip aside under raw/. Neither path rebuilds it."""
        library, _ = self._library()
        scene = visible_scene(library, set_id, self._show_private())
        if action == "approve":
            return clip_review.approve(library.dir, scene.id, segment_id, words)
        if words is not None:
            raise RouteRefused("words are only for saving a clip")
        if action == "reject":
            return clip_review.reject(library.dir, scene.id, segment_id)
        raise RouteRefused(f"unknown review {action!r}")

    def tag_clip(self, set_id, segment_id, tags):
        """Write feel tags onto one built clip of a visible set. A bad shape is refused before any write."""
        library, _ = self._library()
        scene = visible_scene(library, set_id, self._show_private())
        return clip_review.set_tags(scene.dir / "manifest.json", segment_id, tags)

    def make_move(self, args):
        return self._guarded("make that move", args, self._make_move)

    def queue_take(self, args):
        """Make another: always one pending row on the active job. Never plays a saved clip instead."""
        return self._guarded("queue another take", args, self._queue_take)

    def _make_move(self, args):
        return self._answer_move(args, force=False)

    def _queue_take(self, args):
        return self._answer_move(args, force=True)

    def _answer_move(self, args, *, force):
        library, _ = self._library()
        scene = self._scene(library, args.get("sceneSet"))
        return commands.answer_move(
            scene, args, self._state().get("pose"), self._outfit(), library.dir,
            force=force, cfg=self._config())

    def call_chips(self):
        library, _problems = self._library()
        scene = self._scene(library, None)
        from . import chips
        return {"ok": True, **chips.list_chips(scene.segments.values(), self._pose(scene), self._outfit())}

    def quote_move(self):
        from . import chips, recipe
        from .durations import seconds_for
        return {"ok": True, **chips.quote_move(recipe.MODEL, seconds_for(self._config(), "spark"))}

    def render_move(self, args):
        return self._guarded("render that move", args, self._render_move)

    def _render_move(self, args):
        if self.clip_renderer is None:
            raise RouteRefused("no clip renderer is wired")
        library, _problems = self._library()
        scene = self._scene(library, args.get("sceneSet"))
        pose = self._pose(scene)
        anchor = scene.anchors.get(pose) if pose else None
        still = anchor.still if anchor is not None else None
        from . import chips
        from .build import aspect_for
        result = chips.render_new_move(
            words=args.get("words"), pose=pose, outfit=self._outfit(),
            segments=scene.segments.values(), shown=args.get("shown"),
            cfg=self._config(), set_dir=scene.dir, still=still,
            renderer=self.clip_renderer, aspect=aspect_for(scene.size))
        return {"ok": True, **result}
