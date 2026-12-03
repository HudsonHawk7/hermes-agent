"""S5's segment maker (video-map DESIGN §6, STORY "S5 — Segment maker"): one anchor still of her becomes
a scene set's whole clip library, off-call, on a typed go.

``hermes avatar-map build <sceneSet>`` reads the set's force.segment-plan.v1 (plan.py — what was asked for),
asks her existing ``video_generate`` seam for the plan's clips as first-and-last frames (MiniMax H3
``minimax-h3-flf2v``, the GM's mix, the anchorIn still first and the anchorOut still last). A bridge's last
frame is the other set's still. There is no reverse loop. Each clip is normalized, then written into the
manifest the gallery and planner already read. ``--segment`` builds one clip and merges that row as pending.
``--segment`` with ``--from-project <id>`` collects a render Sogni was already paid for (fetched by id,
nothing submitted). Rejected clips are set aside under ``raw/`` and never play.

Never unasked: settings, the plan and the anchor still are read but never written; every write stays inside
the one scene-set folder (plus one line in the skin's library index, added there only when its first base clips are ready). There is no
hidden retry — a failed clip is refused into the manifest and the GM re-runs the build on his word.
"""
import copy
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import anchors, ffmpeg, manifest, normalize, prompts, receipt, recipe, sheet
from .commands import stamp_tags
from . import plan as plan_module
from . import review
from .ffmpeg import NormalizeError
from .force_media_core import credentials, jobs, sogni, video_loras
from .force_media_core.errors import StillRunning
from .force_media_core.errors import LateFetchError
from .force_media_core.local_pictures import picture_size, within_folder
from .force_media_core.output import result_path
from .force_media_core.settings import SettingsError


class BuildError(RuntimeError):
    pass


SOGNI_PROJECT = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")


@dataclass
class BuiltSegment:
    id: str
    kind: str
    state: str                # "ready" or "rejected" (manifest.STATES)
    file: str                 # the clip's path relative to the set folder
    duration_ms: int
    score: "float | None"
    note: str = ""


@dataclass
class BuildResult:
    skin: str
    set_id: str
    folder: Path
    manifest_path: Path
    bar: "float | None"
    segments: list = field(default_factory=list)      # BuiltSegment, in plan order
    warnings: list = field(default_factory=list)

    @property
    def ready(self):
        return [s for s in self.segments if s.state == "ready"]

    @property
    def rejected(self):
        return [s for s in self.segments if s.state == "rejected"]


def aspect_for(size):
    """The provider's aspect word for this set's frame: landscape, portrait, or square."""
    width, height = size
    if width > height:
        return "landscape"
    if width == height:
        return "square"
    return "portrait"


def frame_size(plan, library):
    """The canvas for this set. A plan with no size keeps avatar_map.size, unchanged."""
    chosen = getattr(plan, "size", None)
    if chosen is not None:
        return tuple(chosen)
    return tuple(library)


_RATIO_WORD = {"landscape": "16:9", "portrait": "9:16", "square": "1:1",
               "16:9": "landscape", "9:16": "portrait", "1:1": "square"}


def _align_video_cfg(cfg, aspect, duration_s=None, image_url=None, frame=None):
    """In-memory copy of video_gen.sogni for one clip: the plan's seconds, the start-frame folder, and
    the provider's portrait/landscape/square size key (a plan may name the aspect as ``9:16``).

    ``frame`` is the set's own size. When set, the provider is asked for that frame, not a different
    bucket that happens to share the aspect word.
    """
    work = copy.deepcopy(cfg)
    section = work.setdefault("video_gen", {}).setdefault("sogni", {})
    if duration_s is not None:
        model = section.get("flf2v_model") or section.get("model") or ""
        if video_loras.is_h3_model(model):
            frames, label = video_loras.snap_h3(duration_s)
            whole = int(float(label))
            section["duration"] = max(video_loras.H3_MIN_S, min(video_loras.H3_MAX_S, whole))
            section["frames"] = frames
        else:
            section["duration"] = int(duration_s)
    if image_url is not None:
        section["image_input_dir"] = str(Path(image_url).resolve().parent)
    key = sogni.VIDEO_ASPECT.get((aspect or "").strip().lower())
    sizes = section.get("sizes")
    if key and isinstance(sizes, dict) and key not in sizes:
        donor = aspect if aspect in sizes else _RATIO_WORD.get(aspect)
        if donor in sizes:
            sizes = dict(sizes)
            sizes[key] = sizes[donor]
            section["sizes"] = sizes
    if frame is not None and key:
        sizes = dict(section.get("sizes") or {})
        sizes[key] = [int(frame[0]), int(frame[1])]
        section["sizes"] = sizes
    return work


def generate_segment(cfg, profile_home, read_secret, child_env, *, prompt, image_url, duration_s, aspect,
                     end_url=None, cli=None, runner=None, project=None, frame=None, variant="call"):
    """One image-to-video call through the girl's existing Sogni seam. The plan's seconds ride in an
    in-memory copy of the config (avatar_map.video_gen.sogni.duration stays the configured default for her
    own tools), and the start-frame allowlist points at the set folder for this run — the only pictures this
    run hands over live there. Forward clips pass end_url so the last frame is --ref-end. With ``project``
    nothing is submitted: the render Sogni was already paid for is fetched by id. ``frame`` is the set's
    size when the plan names one; left out, the aspect bucket is used as before. Library clips are idle/call
    (one person); variant defaults to call so scene-multi hands-busy never lands on a solo clip."""
    work = _align_video_cfg(cfg, aspect, duration_s=duration_s, image_url=image_url, frame=frame)
    runner = runner or jobs.run_child
    if project is not None:
        values = sogni.video_settings(work, aspect, with_image=True)
        return _collect_paid_render(profile_home, read_secret, child_env, project=project,
                                    dest=result_path(values["output_dir"], "sogni", "video", "mp4"),
                                    wait_s=values["late_fetch"], cli=cli, runner=runner,
                                    why=f"Sogni is still making this video (project {project}); "
                                        f"fetched by id, not submitted again")
    extra = {}
    if end_url is not None:
        extra["end_url"] = str(end_url)
    try:
        return sogni.make_video(work, profile_home, read_secret, child_env,
                                prompt=prompt, aspect=aspect, image_url=str(image_url),
                                cli=cli, runner=runner, variant=variant, **extra)
    except StillRunning as exc:
        # A build is not a chat tool call: wait out the paid render (late_fetch_seconds) instead of
        # rejecting the clip and paying for it again on the next build.
        if not exc.project or not exc.dest or not exc.late_fetch:
            raise
        return _collect_paid_render(profile_home, read_secret, child_env, project=exc.project, dest=exc.dest,
                                    wait_s=exc.late_fetch, cli=cli, runner=runner, why=str(exc))


def _collect_paid_render(profile_home, read_secret, child_env, *, project, dest, wait_s, cli, runner, why):
    """Wait out a render already paid for. When it still is not there the clip stays StillRunning with its
    project id, so the next build fetches it again instead of paying twice."""
    try:
        return sogni.fetch_video(profile_home, read_secret, child_env, project=project, dest=dest,
                                 wait_s=wait_s, cli=cli, runner=runner)
    except LateFetchError as late:
        raise StillRunning(f"{why} (late fetch: {late})", project=project, dest=dest,
                           late_fetch=wait_s) from late


def _effective_prompt(segment, persona=None):
    """The banked wording plus the GM's mix. An idle clip is worded from the persona record.
    A closer or bridge that starts and ends on the same pose also asks the model to return to it."""
    text = segment.prompt.strip()
    if segment.tags.get("idle") and persona:
        text = prompts.idle_prompt(text, persona, segment.duration_s)
    text = recipe.apply_prompt(text)
    if (segment.kind in plan_module.FORWARD and segment.anchor_in == segment.anchor_out
            and prompts.FORWARD_RETURN not in text):
        text = f"{text}, {prompts.FORWARD_RETURN}"
    return text


def _land_clip(raw, dest, fps, size):
    """Write the playable clip at the length the model returned. Both ends are stills, so there is no reverse loop."""
    return normalize.normalize(raw, dest, fps, size)


def _duration_ok(duration_ms):
    # 2000-15100 ms. A 15 s clip (362 frames, 15.08 s) stays inside. normalize does not trim it.
    return manifest.MIN_MS <= duration_ms <= manifest.MAX_MS


def _provision_anchor(set_dir, size, anchor, source, size_door="avatar_map.size"):
    """The pose still into anchors/, at the library's own size so every seam check works on one canvas.
    With ``source`` the GM's picked picture is copied in (that was the ask); without it the still must
    already be there — a rebuild of a set."""
    target = set_dir / anchor.still
    if source is not None:
        src = Path(source)
        if not src.is_file():
            raise BuildError(f"--anchor {source}: no such picture to build from")
        if src.suffix.lower() != Path(anchor.still).suffix.lower():
            raise BuildError(f"--anchor {source} is a {src.suffix or 'no-type'} file but the plan's "
                             f"{anchor.id} still is {anchor.still} — the file types must match")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
    if not target.is_file():
        raise BuildError(f"anchor {anchor.id}: no still at {anchor.still} under the set folder — "
                         f"hand the build one with --anchor <picture> (the GM picks it)")
    got = picture_size(target)
    if got == tuple(size):
        return target
    if source is None:
        measured = f"{got[0]}x{got[1]}" if got else "unreadable"
        where = (f"the library's {size[0]}x{size[1]} (avatar_map.size)" if size_door == "avatar_map.size"
                 else f"the set's {size[0]}x{size[1]} ({size_door})")
        raise BuildError(f"anchor {anchor.id}: {anchor.still} is {measured}, not {where} — hand the "
                         f"original with --anchor so the build can fit it to the canvas, or fix it yourself")
    scaled = ffmpeg.local_dest(target.with_name(target.stem + ".scaled" + target.suffix),
                               "fit the anchor still to the library canvas")
    ffmpeg.run([ffmpeg.tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(target),
                "-vf", f"scale={size[0]}:{size[1]}:flags=lanczos", "-frames:v", "1", str(scaled)],
               "fit the anchor still to the library canvas")
    scaled.replace(target)
    got = picture_size(target)
    if got != tuple(size):
        measured = f"{got[0]}x{got[1]}" if got else "unreadable"
        raise BuildError(f"anchor {anchor.id}: the fitted still probed {measured}, "
                         f"not {size[0]}x{size[1]} — inspect {target}")
    return target


def _companion_slug(cfg, explicit):
    if explicit:
        return explicit
    slug = (cfg.get("companion") or {}).get("slug")
    if isinstance(slug, str) and slug.strip():
        return slug.strip()
    raise BuildError("which girl's library is this? Give --skin <folder> (or set companion.slug in her "
                     "profile's config.yaml)")


def build_set(cfg, profile_home, read_secret, child_env, *, skin, set_id, plan_path=None, anchor=None,
              segment_id=None, cli=None, runner=None, from_project=None):
    """The whole build for one scene set. Refuses before its first write when a setting, the plan, the
    anchor or the Sogni token is missing — each refusal names its door."""
    if from_project is not None:
        if segment_id is None:
            raise BuildError("--from-project needs --segment: one paid Sogni render is one clip")
        if not SOGNI_PROJECT.fullmatch(from_project):
            raise BuildError(f"--from-project {from_project!r} is not a Sogni project id (8-4-4-4-12 hex)")
    # settings first, each by name (settings law)
    root = manifest.library_dir(cfg)
    fps = manifest.library_fps(cfg)
    library = manifest.library_size(cfg)
    bar = manifest.anchor_match_min(cfg)
    skin = _companion_slug(cfg, skin)
    plan_module.plain_name(skin, "the skin")
    plan_module.plain_name(set_id, "the scene set")

    set_dir = Path(root) / skin / set_id
    plan_file = Path(plan_path) if plan_path else set_dir / "plan.json"
    if not plan_file.is_file():
        raise BuildError(f"no segment plan for {set_id}: give --plan <file> or place a "
                         f"force.segment-plan.v1 at {plan_file}")
    plan = plan_module.load_plan(plan_file, cfg)
    size = frame_size(plan, library)
    aspect = aspect_for(size)
    if plan.set_id != set_id:
        raise BuildError(f"the plan at {plan_file} is for {plan.set_id}, not {set_id} — nothing built")
    chosen = list(plan.segments)
    if segment_id is not None:
        chosen = [segment for segment in plan.segments if segment.id == segment_id]
        if len(chosen) != 1:
            raise BuildError(f"segment {segment_id!r} is not in the plan for set {set_id}")
    if any(segment.tags.get("idle") for segment in chosen) and not plan.persona:
        raise BuildError("an idle clip needs a persona record on the plan — her look is read from that record, not from source")
    for segment in chosen:
        if segment.kind != "base":
            gap = review.feel_gap(segment.tags)
            if gap:
                raise BuildError(f"{segment.id}: {gap} — refusing to build an untagged non-base clip")
        if getattr(segment, "target_set", None):
            _target_anchor_still(root, skin, segment.target_set, segment.anchor_out)

    primary = plan.anchors[plan.primary_anchor_id]
    if anchor is None and not (set_dir / primary.still).is_file():
        raise BuildError(f"anchor {primary.id}: no still at {primary.still} under {set_dir} and no --anchor "
                         f"given — the GM picks the still (one clean shot of her standing in the scene)")

    ffmpeg.tool("ffmpeg")
    ffmpeg.tool("ffprobe")
    cfg = recipe.apply(cfg)
    aligned = _align_video_cfg(cfg, aspect, frame=plan.size)
    sogni.video_settings(aligned, aspect, with_image=True)
    sogni._flf2v_model(aligned)
    try:
        credential = credentials.resolve(sogni.PROVIDER, profile_home, sogni.LOCAL_KEY_NAME, read_secret)
    except credentials.CredentialError as exc:
        raise BuildError(f"video_gen.sogni.token: no Sogni key on this profile ({exc}) — the build asks "
                         f"Sogni for real clips and never runs without the go")
    if not credential.key:
        raise BuildError("video_gen.sogni.token: no Sogni key on this profile — the build asks Sogni for "
                         "real clips and never runs without the go")

    warnings = []
    if bar is None:
        warnings.append("avatar_map.anchor_match_min is not set: nothing will be set aside — every clip is "
                        "marked ready with its score, as the setting's note says")

    set_dir.mkdir(parents=True, exist_ok=True)
    (set_dir / "raw").mkdir(exist_ok=True)
    (set_dir / "segments").mkdir(exist_ok=True)
    if plan_file.resolve() != (set_dir / "plan.json").resolve():
        shutil.copyfile(plan_file, set_dir / "plan.json")

    size_door = "avatar_map.size" if plan.size is None else "the plan's size"
    anchor_paths = {aid: _provision_anchor(set_dir, size, plan_anchor,
                                           anchor if aid == plan.primary_anchor_id else None,
                                           size_door=size_door)
                    for aid, plan_anchor in plan.anchors.items()}

    segments = []
    for segment in chosen:
        record = {"name": segment.name, "kind": segment.kind,
                  "anchorIn": segment.anchor_in, "anchorOut": segment.anchor_out}
        try:
            end_url, score_still = _end_frames(set_dir, root, skin, segment, anchor_paths)
            variant = "idle" if segment.tags.get("idle") else "call"
            clip = generate_segment(cfg, profile_home, read_secret, child_env,
                                    prompt=_effective_prompt(segment, plan.persona),
                                    image_url=anchor_paths[segment.anchor_in],
                                    duration_s=segment.duration_s, aspect=aspect,
                                    end_url=end_url, cli=cli, runner=runner, project=from_project,
                                    frame=plan.size, variant=variant)
            raw_copy = set_dir / "raw" / f"{segment.id}.mp4"
            shutil.copyfile(clip["path"], raw_copy)     # the provider's original, kept for re-normalize
            final = set_dir / "segments" / f"{segment.id}.mp4"
            _land_clip(raw_copy, final, fps, size)
            probed = normalize.probe(final)
            if not _duration_ok(probed.duration_ms):
                score = None
                state = "rejected"
                note = (f"durationMs {probed.duration_ms} is outside "
                        f"{manifest.MIN_MS}-{manifest.MAX_MS} (avatar_map loader will not play it)")
            else:
                score = anchors.anchor_match(final, score_still)
                state, note = anchors.judge(score, bar)
            if segment_id is not None and state == "ready":
                state = "pending"
                note = (note + "; " if note else "") + "pending: waiting for the GM"
            relative = Path("segments") / f"{segment.id}.mp4"
            if state == "rejected":
                aside = set_dir / "raw" / f"{segment.id}.rejected.mp4"
                final.replace(aside)                     # set aside: never from segments/, never plays
                relative = Path("raw") / f"{segment.id}.rejected.mp4"
            record.update(file=relative.as_posix(), durationMs=probed.duration_ms,
                          loopable=segment.kind == "base", audio="muted", state=state,
                          tags=stamp_tags(segment.tags, segment.id, segment.name))
            if score is not None:
                record["anchorMatch"] = round(score, 4)
            if note:
                record["note"] = note
            kept = set_dir / relative
            if plan.persona and kept.is_file():
                receipt.stamp(kept, plan.persona["id"],
                              receipt.anchor_sha256(anchor_paths[segment.anchor_in]),
                              source_sidecar=clip.get("sidecar"))
            segments.append(BuiltSegment(segment.id, segment.kind, state, record["file"],
                                         probed.duration_ms, record.get("anchorMatch"), note or ""))
        except RuntimeError as exc:
            # the clip is refused, never silently skipped: it lands in the manifest rejected with its why
            note = f"generation failed: {exc}"
            record.update(file=f"segments/{segment.id}.mp4", durationMs=segment.duration_s * 1000,
                          loopable=segment.kind == "base", audio="muted", state="rejected",
                          tags=stamp_tags(segment.tags, segment.id, segment.name), note=note)
            segments.append(BuiltSegment(segment.id, segment.kind, "rejected", record["file"],
                                         record["durationMs"], None, note))

    _write_manifest(set_dir, plan, skin, fps, size, segments, chosen, segment_id)
    landed = [item for item in segments if item.file and (set_dir / item.file).is_file()]
    if plan.persona and landed:
        sheet.write_sheet(set_dir, set_dir / plan.anchors[plan.primary_anchor_id].still,
                          [{"id": item.id, "path": set_dir / item.file} for item in landed])
    manifest_path = set_dir / "manifest.json"
    try:
        review.list_when_base_ready(Path(root) / skin, set_id)
    except manifest.ManifestError as exc:
        raise BuildError(str(exc)) from exc
    return BuildResult(skin, set_id, set_dir, manifest_path, bar, segments=segments, warnings=warnings)


def _records_in_order(segments, chosen):
    rows = []
    for built, planned in zip(segments, chosen):
        row = {"id": built.id, "name": planned.name, "kind": built.kind, "file": built.file,
               "durationMs": built.duration_ms, "loopable": planned.kind == "base", "audio": "muted",
               "state": built.state, "anchorIn": planned.anchor_in, "anchorOut": planned.anchor_out,
               "tags": dict(planned.tags), "recipe": recipe.line()}
        if built.score is not None:
            row["anchorMatch"] = built.score
        if built.note:
            row["note"] = built.note
        if planned.target_set:
            row["targetSet"] = planned.target_set
        rows.append(row)
    return rows


def _write_manifest(set_dir, plan, skin, fps, size, segments, chosen, segment_id):
    path = set_dir / "manifest.json"
    built_rows = _records_in_order(segments, chosen)
    if segment_id and path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data.get("segments")
        if not isinstance(rows, list):
            rows = []
        new = built_rows[0]
        for index, row in enumerate(rows):
            if isinstance(row, dict) and row.get("id") == new["id"]:
                rows[index] = new
                break
        else:
            rows.append(new)
        data["segments"] = rows
    else:
        data = {"schema": manifest.SCHEMA, "name": plan.name, "skin": skin, "sceneSet": plan.set_id,
                "private": plan.private, "fps": fps, "size": list(size), "anchors":
                {aid: {"name": a.name, "still": a.still} for aid, a in plan.anchors.items()},
                "primaryAnchor": plan.primary_anchor_id, "segments": built_rows}
    data["recipe"] = recipe.line()
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def _end_frames(set_dir, root, skin, segment, anchor_paths):
    """The last-frame still the model gets, and the still the score is measured against.

    Same-set clips use this set's anchorOut still for both. A bridge copies the target set's still into
    this set so the picture allowlist can hand it over, and the score stays on the target still itself.
    """
    target = getattr(segment, "target_set", None)
    if not target:
        still = anchor_paths[segment.anchor_out]
        return still, still
    source = _target_anchor_still(root, skin, target, segment.anchor_out)
    dest = set_dir / "anchors" / f"{segment.id}-end{source.suffix.lower()}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file() or dest.read_bytes() != source.read_bytes():
        shutil.copyfile(source, dest)
    return dest, source


def _target_anchor_still(root, skin, target_set, anchor_id):
    """The other set's still for this anchor. Missing is a named refusal, before any clip is asked for."""
    folder = Path(root) / skin / target_set
    library = str(Path(root).resolve())
    for name in ("manifest.json", "plan.json"):
        path = folder / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        anchor = (data.get("anchors") or {}).get(anchor_id) if isinstance(data, dict) else None
        if isinstance(anchor, dict) and isinstance(anchor.get("still"), str):
            still = (folder / anchor["still"]).resolve()
            if within_folder(str(still), library) and still.is_file():
                return still
    fallback = (folder / "anchors" / f"{anchor_id}.png").resolve()
    if within_folder(str(fallback), library) and fallback.is_file():
        return fallback
    raise BuildError(
        f"bridge target set {target_set!r} has no still for anchor {anchor_id!r} "
        f"(looked in its manifest, its plan, and anchors/{anchor_id}.png)")


def tag_clips(cfg, *, skin, set_id, clip_id=None, tags=None, from_file=None):
    """Write feel tags onto built clips of one set. ``--from-file`` is an object with a clips map
    (each value is tags, or an object with a tags field). A bad shape is refused before that clip is written."""
    root = manifest.library_dir(cfg)
    skin = _companion_slug(cfg, skin)
    plan_module.plain_name(set_id, "the scene set")
    manifest_path = Path(root) / skin / set_id / "manifest.json"
    if from_file:
        path = Path(from_file)
        if not path.is_file():
            raise BuildError(f"no tags file at {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise BuildError(f"tags file is not valid JSON: {path} ({exc})") from None
        clips = payload.get("clips") if isinstance(payload, dict) else None
        if not isinstance(clips, dict) or not clips:
            raise BuildError("--from-file must be an object with a clips map")
        written = []
        for clip, row in clips.items():
            feel = row.get("tags") if isinstance(row, dict) and "tags" in row else row
            review.set_tags(manifest_path, clip, feel)
            written.append(clip)
        return written
    if not clip_id or not isinstance(tags, dict):
        raise BuildError("give a clip and --emotion --energy --camera, or --from-file")
    review.set_tags(manifest_path, clip_id, tags)
    return [clip_id]


def add_arguments(parser):
    """The CLI door: hermes avatar-map build <sceneSet> [--plan --anchor --skin]."""
    verbs = parser.add_subparsers(dest="verb", required=True)
    build_verb = verbs.add_parser(
        "build", help="make one scene set's clip library from its segment plan and one anchor still")
    build_verb.add_argument("scene_set", help="the set's folder name (a plain word, e.g. kitchen-morning)")
    build_verb.add_argument("--plan", default=None,
                            help="a force.segment-plan.v1 file; the set folder's plan.json when omitted")
    build_verb.add_argument("--anchor", default=None,
                            help="the still picked for the primary pose; copied into the set. Needed on the "
                                 "first build of a set.")
    build_verb.add_argument("--segment", default=None,
                            help="build only this clip id and merge that row; the other rows stay")
    build_verb.add_argument("--from-project", default=None,
                            help="with --segment: collect this Sogni project (a render already paid for) "
                                 "instead of submitting the clip again")
    build_verb.add_argument("--skin", default=None,
                            help="whose library (a folder under avatar_map.library_dir); her own profile's "
                                 "companion.slug when omitted")
    tags_verb = verbs.add_parser(
        "tags", help="write feel tags onto a built clip (emotion, energy, camera, keywords)")
    tags_verb.add_argument("scene_set", help="the set's folder name")
    tags_verb.add_argument("clip", nargs="?", default=None, help="the clip id; omit with --from-file")
    tags_verb.add_argument("--emotion", default=None)
    tags_verb.add_argument("--energy", default=None)
    tags_verb.add_argument("--camera", default=None)
    tags_verb.add_argument("--keyword", action="append", default=None, help="a lowercase phrase; repeat for more")
    tags_verb.add_argument("--from-file", default=None,
                           help="a JSON object with a clips map; each value is tags or {tags: ...}")
    tags_verb.add_argument("--skin", default=None,
                           help="whose library; her own profile's companion.slug when omitted")
    return parser


def run_cli(args, cfg, profile_home, read_secret, child_env):
    if args.verb == "tags":
        return _run_tags(args, cfg)
    if args.verb != "build":
        print(f"avatar-map: unknown verb {args.verb!r} (build or tags)", file=sys.stderr)
        raise SystemExit(2)
    try:
        result = build_set(cfg, profile_home, read_secret, child_env,
                           skin=args.skin, set_id=args.scene_set, plan_path=args.plan, anchor=args.anchor,
                           segment_id=getattr(args, "segment", None),
                           from_project=getattr(args, "from_project", None))
    except (BuildError, SettingsError, plan_module.PlanError, NormalizeError) as exc:
        print(f"avatar-map build: {exc}", file=sys.stderr)
        raise SystemExit(1)
    for segment in result.segments:
        line = f"  {segment.id:<28} {segment.state}"
        if segment.score is not None:
            line += f"  (last frame on {segment.kind}: {segment.score:.2f})"
        if segment.note:
            line += f"  {segment.note}"
        print(line)
    for warning in result.warnings:
        print(f"  note: {warning}")
    print(f"manifest: {result.manifest_path}")
    print(recipe.line())
    waiting = sum(1 for segment in result.segments if segment.state == "pending")
    print(f"{len(result.ready)} ready, {waiting} pending, {len(result.rejected)} rejected — "
          f"pending waits for the GM and never plays; rejected clips sit aside under raw/")
    return 0


def _run_tags(args, cfg):
    tags = None
    if args.from_file is None:
        tags = {"emotion": args.emotion, "energy": args.energy, "camera": args.camera}
        if args.keyword:
            tags["keywords"] = args.keyword
    try:
        written = tag_clips(cfg, skin=args.skin, set_id=args.scene_set, clip_id=args.clip,
                            tags=tags, from_file=args.from_file)
    except (BuildError, SettingsError, plan_module.PlanError, manifest.ManifestError) as exc:
        print(f"avatar-map tags: {exc}", file=sys.stderr)
        raise SystemExit(1)
    for clip in written:
        print(f"  tagged {clip}")
    print(f"{len(written)} tagged")
    return 0


def child_env_with_key(key):
    """CLI adapter: the host's env plus the Sogni token, nothing else added."""
    env = dict(os.environ)
    env[sogni.LOCAL_KEY_NAME] = key
    return env
