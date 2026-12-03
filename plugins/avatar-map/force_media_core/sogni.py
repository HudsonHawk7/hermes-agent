"""Sogni pictures and video through the installed ``sogni-agent`` CLI. The model only gives a prompt, an aspect and
optional reference / start pictures; the model ids, LoRAs, face anchor, adult filter, sizes, wait and folders are
configured, so a typed command or a fake file can no longer happen."""
import contextlib
import math
import re
import shutil
import tempfile
import time
from pathlib import Path

from .credentials import PACKAGE_SECRET_NAMES
from .credentials import resolve
from .errors import LikenessRequired
from .errors import LiveGateClosed
from .errors import ProviderTimeout
from .errors import StillRunning
from .jobs import dotenv_names
from .jobs import run_child
from .jobs import without_secret_names
from . import cast_who
from .local_pictures import PictureRefused
from .local_pictures import allowed_clip
from .local_pictures import allowed_picture
from .local_pictures import picture_size
from .local_pictures import inbound_attachment_roots
from .local_pictures import picture_text
from .local_pictures import read_picture
from .output import require_result
from .output import result_path
from . import sent_recipe
from .video_clips import extract_last_frame
from .video_clips import make_movie  # noqa: F401  (video_stitch + tests import it from here)
from .scene_engine import PROVIDER as SCENE_PROVIDER  # noqa: F401  (the scene branch's provider name)
from . import scene_engine
from .settings import SettingsError
from .settings import require
from . import styles
from . import video_loras

PROVIDER = "Sogni"
LOCAL_KEY_NAME = "SOGNI_API_KEY"
PREFIX = "image_gen.sogni"
VIDEO_PREFIX = "video_gen.sogni"
CLI_MODULE = ("node_modules", "@sogni-ai", "sogni-creative-agent-skill", "sogni-agent.mjs")
# Extra seconds a CLI window may take beyond its own -t wait before it is killed (start-up and download).
CHILD_GRACE_S = 20
# Hermes' tool executor stops a tool at 420 s (agent/tool_executor.py:136).
MAX_TOTAL_S = 390
MIN_FOLLOW_UP_S = 10
# Background late fetch is outside the tool budget (see late_fetch.MAX_LATE_FETCH_S).
MAX_LATE_FETCH_S = 3600
_PROJECT_ID = re.compile(r"\b([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})\b")
STOPPED_WAITING = "Stopped waiting"
# What the CLI prints (not under -q) the moment Sogni accepts (and charges for) a project, before it waits.
SUBMITTED = "Submitted Sogni project"
_SUBMITTED_ID = re.compile(SUBMITTED + r" ([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})\b")


def _submitted_project(exc):
    """The Sogni project a stopped CLI had already submitted, read from what it printed before the kill."""
    found = _SUBMITTED_ID.search(getattr(exc, "output", "") or "")
    return found.group(1) if found else None


def _child_stopped(exc, what, prefix, *, out=None, late_fetch=None, known=None):
    """A CLI killed at its limit. If it had already submitted a project, that paid render is still going:
    StillRunning with its id (so a caller fetches it instead of paying again); otherwise ProviderTimeout.
    ``known`` is a project id the first window already reported (the kill hit the follow-up fetch)."""
    project = known or _submitted_project(exc)
    if project and out and late_fetch:
        return StillRunning(
            f"Sogni is still making this {what} (project {project}); the CLI was stopped before it finished; "
            f"it was not cancelled",
            project=project, dest=out, late_fetch=late_fetch)
    if project:
        return ProviderTimeout(f"{prefix}: {exc}; it had submitted project {project} "
                               f"(fetch it with sogni-agent --result {project} --wait)")
    return ProviderTimeout(f"{prefix}: {exc}")
# Sogni's identity-edit models take 1-2 context images of 512-2048 px (SKILL.md 3.60.4, line 338); the face
# anchor is one of them.
MAX_REFERENCES = 2
REFERENCE_SIDES = (512, 2048)
REFERENCE_USE = "used as references"
# Hermes video_gen aspect_ratio strings -> the sizes.* keys in config (same three buckets as pictures).
VIDEO_ASPECT = {"16:9": "landscape", "9:16": "portrait", "1:1": "square",
                "landscape": "landscape", "portrait": "portrait", "square": "square"}


def child_environment(base_env, profile_home, key):
    """Hermes' scrubbed env minus every secret of this package and of the profile's .env, plus the one Sogni key.
    SOGNI_CREDENTIALS_PATH points at a file that never exists, so a stray ~/.config/sogni/credentials cannot win
    over the key the Force DB gave (sogni-agent reads that file first)."""
    names = [*PACKAGE_SECRET_NAMES, *dotenv_names(Path(profile_home) / ".env")]
    env = without_secret_names(base_env, names)
    env[LOCAL_KEY_NAME] = key
    env["SOGNI_CREDENTIALS_PATH"] = str(Path(profile_home) / "force-media-no-sogni-credentials-file")
    return env


def resolve_cli():
    """``[node, sogni-agent.mjs]``: the npm ``.cmd`` shim is skipped so cmd.exe never re-parses the prompt."""
    shim = shutil.which("sogni-agent")
    node = shutil.which("node")
    if not shim or not node:
        return None
    script = Path(shim).resolve().parent.joinpath(*CLI_MODULE)
    return [node, str(script)] if script.is_file() else None


def _is_size(value):
    return isinstance(value, list) and len(value) == 2 and all(type(n) is int and n > 0 for n in value)


def _is_lora(item):
    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
        return False
    strength = item.get("strength")
    if not (isinstance(strength, (int, float)) and not isinstance(strength, bool) and math.isfinite(strength)):
        return False
    if "trigger" in item:
        trigger = item["trigger"]
        if not (isinstance(trigger, str) and trigger.strip()):
            return False
    return True


def _text_or_null(value):
    return value is None or bool(value.strip())


def settings(cfg, aspect):
    model = require(cfg, PREFIX + ".model", str, lambda value: bool(value.strip()))
    no_filter = require(cfg, PREFIX + ".no_filter", bool)
    wait = require(cfg, PREFIX + ".wait_seconds", int, lambda value: value > 0)
    # Separate window for the background --result fetch after wait_seconds expires (chat late delivery).
    late_fetch = require(cfg, PREFIX + ".late_fetch_seconds", int, lambda value: value > 0)
    output_dir = require(cfg, PREFIX + ".output_dir", str, lambda value: bool(value.strip()))
    width, height = require(cfg, f"{PREFIX}.sizes.{aspect}", list, _is_size)
    loras = require(cfg, PREFIX + ".loras", list, lambda value: all(_is_lora(item) for item in value))
    identity_model = require(cfg, PREFIX + ".identity_model", (str, type(None)), _text_or_null)
    # identity_reference is kept as a named NULL setting for install/verify, but never used as a face
    # anchor — who= + cast_root owns faces (v2). A leftover path is ignored, not auto-defaulted.
    identity_reference = require(cfg, PREFIX + ".identity_reference", (str, type(None)), _text_or_null)
    screenshots_dir = require(cfg, PREFIX + ".screenshots_dir", (str, type(None)), _text_or_null)
    image_input_dir = require(cfg, PREFIX + ".image_input_dir", str, lambda value: bool(value.strip()))
    cast_root = require(cfg, PREFIX + ".cast_root", (str, type(None)), _text_or_null)
    self_character_id = require(cfg, PREFIX + ".self_character_id", (str, type(None)), _text_or_null)
    him_character_id = require(cfg, PREFIX + ".him_character_id", (str, type(None)), _text_or_null)
    if wait + 2 * CHILD_GRACE_S > MAX_TOTAL_S:
        raise SettingsError(f"{PREFIX}.wait_seconds must be at most {MAX_TOTAL_S - 2 * CHILD_GRACE_S} seconds "
                            f"so the whole tool call fits in {MAX_TOTAL_S} seconds")
    if late_fetch > MAX_LATE_FETCH_S:
        raise SettingsError(f"{PREFIX}.late_fetch_seconds must be at most {MAX_LATE_FETCH_S} seconds")
    if identity_reference is not None and identity_model is None:
        raise SettingsError(f"{PREFIX}.identity_reference is set but {PREFIX}.identity_model is null; "
                            f"a face reference needs the identity model")
    return {"model": model.strip(), "no_filter": no_filter, "wait": wait, "late_fetch": late_fetch,
            "output_dir": output_dir, "width": width, "height": height,
            "loras": [(lora["id"].strip(), lora["strength"]) for lora in loras],
            "identity_model": identity_model.strip() if identity_model else None,
            "identity_reference": identity_reference, "screenshots_dir": screenshots_dir,
            "image_input_dir": image_input_dir,
            "cast_root": cast_root.strip() if cast_root else None,
            "self_character_id": self_character_id.strip().lower() if self_character_id else None,
            "him_character_id": him_character_id.strip().lower() if him_character_id else None}


def _local_reference(text, roots, setting=""):
    """``(path, bytes)``: the bytes are read once and every check runs on them, never on the file again."""
    try:
        path = allowed_picture(text, roots, use=REFERENCE_USE)
        data = read_picture(path)
    except FileNotFoundError:
        raise RuntimeError(f"{setting}{text} is not a readable local file") from None
    size = picture_size(data)
    low, high = REFERENCE_SIDES
    if size is None:
        raise PictureRefused(f"{setting}{text}: cannot read the size of this picture")
    if not all(low <= side <= high for side in size):
        raise PictureRefused(f"{setting}{text} is {size[0]}x{size[1]}; Sogni's identity edit takes pictures with "
                             f"both sides {low}-{high} px")
    return path, data


def references(values, image_url=None, reference_image_urls=None, who=None, profile_home=None):
    """``(pictures, legend)`` where pictures is ``[(path, bytes), ...]``.

    Scene / caller refs first, who-faces LAST (Sogni identity-edit is person-last).
    ``identity_reference`` is never attached. ``who`` is required when cast faces are
    advertised; ``who=none`` is scenery (zero ``-c``); one person allows one extra ref;
    two people take both slots + a face-from-picture legend; three+ is refused.
    ``profile_home`` adds this profile's Hermes native-inputs attachment folder as an allowed root.
    """
    advertised = cast_who.advertised_who_enum(
        values["cast_root"], values["self_character_id"], values["him_character_id"], pairs=True)
    who_ids = []
    legend = None
    if advertised is not None:
        if who is None or (isinstance(who, str) and not str(who).strip()):
            raise PictureRefused("who is required")
        token = who.strip().lower() if isinstance(who, str) else who
        if token not in advertised:
            raise PictureRefused(f"unknown who value {who!r}")
        who_ids = cast_who.character_ids_for_who(
            who, values["self_character_id"], values["him_character_id"])
        if len(who_ids) > MAX_REFERENCES:
            raise PictureRefused(
                f"identity-edit takes at most {MAX_REFERENCES} people; got {len(who_ids)}")
        if len(who_ids) == 2:
            legend = cast_who.face_legend(who_ids)
    elif who is not None and isinstance(who, str) and who.strip():
        # Cast off: who is not advertised; a stray who is refused so it cannot silently no-op.
        raise PictureRefused(
            f"who is not available (cast_root is off or no approved face); got {who!r}")

    asked = [text.strip() for text in (image_url, *(reference_image_urls or ()))
             if isinstance(text, str) and text.strip()]

    if advertised is not None and not who_ids:
        # who=none: text model, zero -c. Caller refs are refused so scenery stays scenery.
        if asked:
            raise PictureRefused("who=none is scenery with no reference pictures")
        return [], None

    if who_ids and values["identity_model"] is None:
        raise SettingsError(f"{PREFIX}.identity_model is null, so who= cannot attach cast faces")
    if asked and values["identity_model"] is None:
        raise SettingsError(f"{PREFIX}.identity_model is null, so pictures cannot use reference images")

    if len(who_ids) == 2 and asked:
        # Said so the model can fix its own call (11/09: the chat stopped after this refusal mid-chat).
        raise PictureRefused(
            f"two people take both of the {MAX_REFERENCES} reference slots; extra reference pictures are refused. "
            f"Retry with ONE of: (a) one person in who plus the picture, e.g. who='me' for a first-person view "
            f"from him, where only her face shows; or (b) who='me_and_him' with no picture, describing the "
            f"earlier picture in the prompt instead")

    workspace = [(PREFIX + ".image_input_dir", values["image_input_dir"])]
    shots = [(PREFIX + ".screenshots_dir", values["screenshots_dir"])] if values["screenshots_dir"] else []
    attachments = inbound_attachment_roots(profile_home)
    cast_roots = ([(PREFIX + ".cast_root", values["cast_root"])] if values["cast_root"] else [])
    caller_roots = workspace + shots + attachments

    # Text-first normalize + de-dupe before any file read; count unique caller pics only.
    wanted, seen = [], set()

    for text in asked:
        candidate = picture_text(text, caller_roots, use=REFERENCE_USE)
        if candidate not in seen:
            seen.add(candidate)
            wanted.append(text)

    count = len(wanted) + len(who_ids)
    if count > MAX_REFERENCES:
        raise PictureRefused(
            f"at most {MAX_REFERENCES} reference pictures fit one picture"
            + ("; one who-face + one extra" if who_ids else "")
            + f"; got {count}")

    who_paths = []
    for character_id in who_ids:
        path = cast_who.face_file(values["cast_root"], character_id)
        # Face must sit under cast_root (text-first allowlist).
        picture_text(str(path), cast_roots, use=REFERENCE_USE)
        who_paths.append((character_id, path))

    pictures = []
    taken = set()
    for text in wanted:
        path, data = _local_reference(text, caller_roots)
        if path not in taken:
            taken.add(path)
            pictures.append((path, data))
    for character_id, path in who_paths:
        if path in taken:
            continue
        data = read_picture(path)
        size = picture_size(data)
        low, high = REFERENCE_SIDES
        if size is None:
            raise PictureRefused(f"cannot read the size of cast face {path}")
        if not all(low <= side <= high for side in size):
            raise PictureRefused(
                f"cast face {path} is {size[0]}x{size[1]}; Sogni's identity edit takes pictures with "
                f"both sides {low}-{high} px")
        # The anchor must be the face crop its cast declares, or one pose becomes every picture.
        cast_who.check_face_anchor(values["cast_root"], character_id, path, size)
        taken.add(path)
        pictures.append((path, data))
    return pictures, legend


def who_extra_parameters(cfg):
    """``capabilities()['extra_parameters']`` for who, or None when cast is off."""
    try:
        section = cfg["image_gen"]["sogni"]
        cast_root = section.get("cast_root")
        self_id = section.get("self_character_id")
        him_id = section.get("him_character_id")
    except (KeyError, TypeError, AttributeError):
        return None
    cast_root = cast_root.strip() if isinstance(cast_root, str) and cast_root.strip() else None
    self_id = self_id.strip().lower() if isinstance(self_id, str) and self_id.strip() else None
    him_id = him_id.strip().lower() if isinstance(him_id, str) and him_id.strip() else None
    snippet = cast_who.who_extra_parameter(cast_root, self_id, him_id, pairs=True)
    return snippet


def reference_capacity(cfg):
    """The ``max_reference_images`` to declare. Hermes' tool schema offers ``image_url`` and, only when this is
    above 1, that many more (tools/image_generation_tool.py:966-976), so 2 would offer 3 pictures while at most 2 fit
    (1 next to a who-face). Declaring 1 offers exactly ``image_url``, which always fits; a second caller picture
    without a who-face still works when sent. 0, and text only, without an identity model."""
    try:
        identity_model = cfg["image_gen"]["sogni"]["identity_model"]
    except (KeyError, TypeError):
        return 0
    return 1 if isinstance(identity_model, str) and identity_model.strip() else 0


def _last_line(result):
    lines = [line.strip() for line in f"{result.stdout}\n{result.stderr}".splitlines() if line.strip()]
    return lines[-1][:300] if lines else "no output"


def _styled(cfg, prompt, *, kind, variant=None):
    """Base rules always apply, even when no style is selected. A style adds its own lines.

    apply_base is the merge. Dropping that call is the revert-and-reproduce for the entry-point tests.
    variant idle/call is the library/call skip for scene-multi lines.
    """
    if kind not in ("picture", "video"):
        raise SettingsError(f"style kind must be picture or video, not {kind!r}")
    style, record = styles.load_active(cfg)
    text, base = styles.apply_base(prompt, kind, variant=variant)
    record = dict(record)
    record["baseRules"] = base
    if variant is not None:
        record["variant"] = variant
    if style is not None:
        text, negative = styles.apply_style(text, style, {"supports_negative_prompt": False}, kind=kind, variant=variant)
    else:
        negative = None
    return text, negative, record


def _video_sent_recipe(values, prompt_as_sent, style=None):
    """What the Sogni CLI was given: model, LoRAs in order, the prompt with triggers, size, duration.
    Nothing the CLI was not given (negative prompt, seed, fps, audio) is invented. The style record is."""
    return sent_recipe.sent_recipe(
        model=values["model"],
        loras=[{key: item[key] for key in ("id", "strength", "trigger", "name") if key in item}
               for item in values["lora_items"]],
        prompt=prompt_as_sent,
        size=f"{values['width']}x{values['height']}",
        duration=values["duration"],
        style=style,
    )


def _made(result, out):
    return result.returncode == 0 and Path(out).is_file() and Path(out).stat().st_size > 0


def _private_copies(folder, pictures):
    """The CLI reads copies of the checked bytes, so a file swapped after the checks is never what it sends."""
    copies = []
    for number, (path, data) in enumerate(pictures, start=1):
        copy = Path(folder) / f"reference-{number}{path.suffix.lower()}"
        copy.write_bytes(data)
        copies.append(copy)
    return copies


def make_picture(cfg, profile_home, read_secret, child_env, *, prompt, aspect, image_url=None,
                 reference_image_urls=None, who=None, cli=None, runner=run_child):
    """``child_env(key)`` returns the complete child environment: Hermes' scrubbed env plus only this key."""
    values = settings(cfg, aspect)
    prompt, _negative, style_record = _styled(cfg, prompt, kind="picture")
    pictures, legend = references(values, image_url, reference_image_urls, who=who, profile_home=profile_home)
    if legend:
        prompt = f"{prompt.rstrip().rstrip('.')}. {legend}"

    model = values["identity_model"] if pictures else values["model"]
    credential = resolve(PROVIDER, profile_home, LOCAL_KEY_NAME, read_secret)
    cli = cli or resolve_cli()
    if cli is None:
        raise RuntimeError("the sogni-agent CLI was not found (needs node on PATH and "
                           "npm i -g @sogni-ai/sogni-creative-agent-skill)")
    out = result_path(values["output_dir"], "sogni", "image", "png")
    env = child_env(credential.key)
    deadline = time.monotonic() + values["wait"]
    # Half the wait for the render, the rest to follow a queued project instead of giving up on it.
    first_window = max(MIN_FOLLOW_UP_S, values["wait"] // 2)
    argv = [*cli, "-m", model, "-w", str(values["width"]), "-h", str(values["height"]),
            "-t", str(first_window), "-o", out]
    if values["no_filter"]:
        argv.append("--no-filter")
    for lora_id, strength in values["loras"]:
        argv += ["--lora", lora_id, "--lora-strength", str(strength)]
    # Never --persona: sogni-agent --persona switches models; cast faces ride -c only.
    with tempfile.TemporaryDirectory(prefix="force-media-references-") as private:
        for copy in _private_copies(private, pictures):
            argv += ["-c", str(copy)]
        argv += ["--", prompt]
        project = None
        try:
            result = runner(argv, env, first_window + CHILD_GRACE_S)
            text = f"{result.stdout}\n{result.stderr}"
            project = _PROJECT_ID.search(text) if STOPPED_WAITING in text else None
            remaining = int(deadline - time.monotonic())
            if not _made(result, out) and project and remaining >= MIN_FOLLOW_UP_S:
                follow_up = [*cli, "-q", "--result", project.group(1), "--wait", "-t", str(remaining), "-o", out]
                result = runner(follow_up, env, remaining + CHILD_GRACE_S)
                text = f"{result.stdout}\n{result.stderr}"
        except TimeoutError as exc:
            raise _child_stopped(exc, "picture", "Sogni did not finish", out=out, late_fetch=values["late_fetch"],
                                 known=project.group(1) if project else None) from None
    picture = {"model": model, "size": f"{values['width']}x{values['height']}", "no_filter": values["no_filter"],
               "references": len(pictures), "note": credential.note}
    if _made(result, out):
        picture["path"] = require_result(out)
        picture["sidecar"] = str(sent_recipe.write_sent_recipe(out, sent_recipe.sent_recipe(
            model=model,
            loras=[{"id": lora_id, "strength": strength} for lora_id, strength in values["loras"]],
            prompt=prompt,
            size=picture["size"],
            style=style_record,
        )))
        return picture
    Path(out).unlink(missing_ok=True)
    if STOPPED_WAITING in text:
        found = _PROJECT_ID.search(text)
        project_id = found.group(1) if found else None
        label = project_id or "unknown"
        raise StillRunning(
            f"Sogni is still making this picture (project {label}) after "
            f"{values['wait']} seconds; it was not cancelled",
            project=project_id,
            dest=out,
            late_fetch=values["late_fetch"],
        )
    last_line = _last_line(result)
    if credential.key:
        last_line = last_line.replace(credential.key, "[key]")
    raise RuntimeError(f"Sogni image generation failed: {last_line}")


def video_settings(cfg, aspect, *, with_image):
    """Every video setting is required in config.yaml. A missing key is an honest error that names it."""
    aspect_key = VIDEO_ASPECT.get((aspect or "").strip().lower()) or VIDEO_ASPECT.get((aspect or "").strip())
    if aspect_key is None:
        raise SettingsError(
            f"aspect_ratio must be one of {', '.join(sorted(set(VIDEO_ASPECT)))}, not {aspect!r}")
    i2v_model = require(cfg, VIDEO_PREFIX + ".model", str, lambda value: bool(value.strip()))
    t2v_model = require(cfg, VIDEO_PREFIX + ".t2v_model", (str, type(None)), _text_or_null)
    if with_image:
        model = i2v_model.strip()
    else:
        if not (isinstance(t2v_model, str) and t2v_model.strip()):
            raise SettingsError(
                f"{VIDEO_PREFIX}.t2v_model is not set in this profile's config.yaml "
                f"(needed for text-to-video with no start picture)")
        model = t2v_model.strip()
    no_filter = require(cfg, VIDEO_PREFIX + ".no_filter", bool)
    wait = require(cfg, VIDEO_PREFIX + ".wait_seconds", int, lambda value: value > 0)
    late_fetch = require(cfg, VIDEO_PREFIX + ".late_fetch_seconds", int, lambda value: value > 0)
    duration = require(cfg, VIDEO_PREFIX + ".duration", int, lambda value: 0 < value <= 30)
    frames = require(cfg, VIDEO_PREFIX + ".frames", (int, type(None)),
                     lambda value: value is None or value > 0)
    width, height = require(cfg, f"{VIDEO_PREFIX}.sizes.{aspect_key}", list, _is_size)
    loras = require(cfg, VIDEO_PREFIX + ".loras", list, lambda value: all(_is_lora(item) for item in value))
    output_dir = require(cfg, VIDEO_PREFIX + ".output_dir", str, lambda value: bool(value.strip()))
    image_input_dir = require(cfg, VIDEO_PREFIX + ".image_input_dir", str, lambda value: bool(value.strip()))
    screenshots_dir = require(cfg, VIDEO_PREFIX + ".screenshots_dir", (str, type(None)), _text_or_null)
    if wait + 2 * CHILD_GRACE_S > MAX_TOTAL_S:
        raise SettingsError(f"{VIDEO_PREFIX}.wait_seconds must be at most {MAX_TOTAL_S - 2 * CHILD_GRACE_S} seconds "
                            f"so the whole tool call fits in {MAX_TOTAL_S} seconds")
    if late_fetch > MAX_LATE_FETCH_S:
        raise SettingsError(f"{VIDEO_PREFIX}.late_fetch_seconds must be at most {MAX_LATE_FETCH_S} seconds")
    video_loras.require_fit(VIDEO_PREFIX, model, loras)
    video_loras.require_h3_size(VIDEO_PREFIX, model, width, height)
    video_loras.require_h3_duration(VIDEO_PREFIX, model, duration, frames)
    return {"model": model, "no_filter": no_filter, "wait": wait, "late_fetch": late_fetch,
            "duration": duration, "frames": frames, "output_dir": output_dir, "width": width, "height": height,
            "loras": [(lora["id"].strip(), lora["strength"]) for lora in loras],
            "lora_items": loras,
            "image_input_dir": image_input_dir, "screenshots_dir": screenshots_dir, "with_image": with_image}


def _https_start_frame(image_url, *, use="the start frame"):
    text = (image_url or "").strip()
    if text.lower().startswith("https://"):
        return text
    if text.lower().startswith("http://"):
        raise PictureRefused(f"{use} must be https or a local file, not plain http")
    return None


def _video_start_frame(values, image_url, profile_home=None, *, use="the start frame"):
    """Local path under image_input_dir, optional screenshots_dir, or this profile's native-inputs; or https."""
    https = _https_start_frame(image_url, use=use)
    if https is not None:
        return https, None
    roots = [(VIDEO_PREFIX + ".image_input_dir", values["image_input_dir"])]
    if values["screenshots_dir"]:
        roots.append((VIDEO_PREFIX + ".screenshots_dir", values["screenshots_dir"]))
    roots.extend(inbound_attachment_roots(profile_home))
    try:
        path = allowed_picture(image_url, roots, use=use)
        data = read_picture(path)
    except FileNotFoundError:
        raise RuntimeError(f"{use} is neither an https link nor a readable local file") from None
    return path, data


def _flf2v_model(cfg):
    """The first+last-frame model, or a named error. NULL means first+last is off."""
    flf2v = require(cfg, VIDEO_PREFIX + ".flf2v_model", (str, type(None)), _text_or_null)
    if not (isinstance(flf2v, str) and flf2v.strip()):
        raise SettingsError(
            f"{VIDEO_PREFIX}.flf2v_model is not set in this profile's config.yaml "
            f"(needed for first+last-frame with an end picture)")
    return flf2v.strip()


def make_video(cfg, profile_home, read_secret, child_env, *, prompt, aspect, image_url=None,
               continue_from=None, end_url=None, cli=None, runner=run_child, variant=None):
    """Render one mp4 through sogni-agent --video.

    ``image_url`` is the start frame (local allowlist or https). ``continue_from`` is a previous clip in
    this profile's video renders; its last frame is extracted and used as that start frame. ``end_url``
    is the last frame (--ref-end) and needs video_gen.sogni.flf2v_model. continue_from cannot be set
    with image_url or with end_url (stitch vs first+last).
    """
    image_text = (image_url or "").strip() or None
    continue_text = (continue_from or "").strip() or None
    end_text = (end_url or "").strip()
    if image_text and continue_text:
        raise PictureRefused("continue_from and image_url are both set")
    if continue_text and end_text:
        raise PictureRefused("continue_from and end_url are both set")
    if end_text and not image_text:
        raise PictureRefused("an end picture needs a start picture")
    values = video_settings(cfg, aspect, with_image=bool(image_text or continue_text))
    if end_text:
        values["model"] = _flf2v_model(cfg)
        video_loras.require_fit(VIDEO_PREFIX, values["model"], values["lora_items"])
        video_loras.require_h3_size(VIDEO_PREFIX, values["model"], values["width"], values["height"])
        video_loras.require_h3_duration(VIDEO_PREFIX, values["model"], values["duration"], values["frames"])
    sent_prompt, _negative, style_record = _styled(cfg, prompt, kind="video", variant=variant)
    sent_prompt = video_loras.with_triggers(sent_prompt, values["lora_items"])
    start_path, start_bytes = (None, None)
    end_path, end_bytes = (None, None)
    continue_clip = None
    if continue_text:
        try:
            continue_clip = allowed_clip(
                continue_text, [(VIDEO_PREFIX + ".output_dir", values["output_dir"])],
                use="the continue_from clip")
        except FileNotFoundError:
            raise RuntimeError(f"continue_from {continue_text} is not a readable local clip") from None
    elif values["with_image"]:
        start_path, start_bytes = _video_start_frame(values, image_url, profile_home=profile_home)
    if end_text:
        end_path, end_bytes = _video_start_frame(
            values, end_url, profile_home=profile_home, use="the end frame")
    credential = resolve(PROVIDER, profile_home, LOCAL_KEY_NAME, read_secret)
    cli = cli or resolve_cli()
    if cli is None:
        raise RuntimeError("the sogni-agent CLI was not found (needs node on PATH and "
                           "npm i -g @sogni-ai/sogni-creative-agent-skill)")
    out = result_path(values["output_dir"], "sogni", "video", "mp4")
    env = child_env(credential.key)
    deadline = time.monotonic() + values["wait"]
    first_window = max(MIN_FOLLOW_UP_S, values["wait"] // 2)
    argv = [*cli, "--video", "-m", values["model"], "-w", str(values["width"]), "-h", str(values["height"]),
            "--duration", str(values["duration"]), "-t", str(first_window), "-o", out]
    if values["frames"] is not None:
        argv += ["--frames", str(values["frames"])]
    if values["no_filter"]:
        argv.append("--no-filter")
    for lora_id, strength in values["loras"]:
        argv += ["--lora", lora_id, "--lora-strength", str(strength)]
    continue_cm = (
        tempfile.TemporaryDirectory(prefix="force-media-continue-") if continue_clip is not None
        else contextlib.nullcontext())
    with continue_cm as extracted:
        if continue_clip is not None:
            frame = Path(extracted) / "last.png"
            extract_last_frame(cli, runner, env, continue_clip, frame)
            start_path = frame
            start_bytes = frame.read_bytes()
        with tempfile.TemporaryDirectory(prefix="force-media-video-ref-") as private:
            run_argv = list(argv)
            if start_bytes is not None:
                copy = Path(private) / f"start{Path(start_path).suffix.lower()}"
                copy.write_bytes(start_bytes)
                run_argv += ["--ref", str(copy)]
            elif start_path is not None:
                run_argv += ["--ref", start_path]
            if end_bytes is not None:
                copy = Path(private) / f"end{Path(end_path).suffix.lower()}"
                copy.write_bytes(end_bytes)
                run_argv += ["--ref-end", str(copy)]
            elif end_path is not None:
                run_argv += ["--ref-end", end_path]
            run_argv += ["--", sent_prompt]
            project = None
            try:
                result = runner(run_argv, env, first_window + CHILD_GRACE_S)
                text = f"{result.stdout}\n{result.stderr}"
                project = _PROJECT_ID.search(text) if STOPPED_WAITING in text else None
                remaining = int(deadline - time.monotonic())
                if not _made(result, out) and project and remaining >= MIN_FOLLOW_UP_S:
                    follow_up = [*cli, "-q", "--result", project.group(1), "--wait", "-t", str(remaining), "-o", out]
                    result = runner(follow_up, env, remaining + CHILD_GRACE_S)
                    text = f"{result.stdout}\n{result.stderr}"
            except TimeoutError as exc:
                raise _child_stopped(exc, "video", "Sogni video did not finish", out=out,
                                     late_fetch=values["late_fetch"],
                                     known=project.group(1) if project else None) from None
    clip = {"model": values["model"], "size": f"{values['width']}x{values['height']}",
            "duration": values["duration"], "no_filter": values["no_filter"],
            "has_start_frame": values["with_image"], "has_end_frame": bool(end_text),
            "note": credential.note}
    sent = _video_sent_recipe(values, run_argv[-1], style_record)
    if _made(result, out):
        clip["path"] = require_result(out)
        clip["out"] = clip["path"]
        clip["sidecar"] = str(sent_recipe.write_sent_recipe(out, sent))
        if continue_clip is not None:
            clip["continued_from"] = str(continue_clip)
        return clip
    Path(out).unlink(missing_ok=True)
    if STOPPED_WAITING in text:
        found = _PROJECT_ID.search(text)
        project_id = found.group(1) if found else None
        label = project_id or "unknown"
        # The recipe was sent; the late fetch delivers the clip to `out`, so its JSON waits beside it.
        sent_recipe.write_sent_recipe(out, sent)
        raise StillRunning(
            f"Sogni is still making this video (project {label}) after "
            f"{values['wait']} seconds; it was not cancelled",
            project=project_id,
            dest=out,
            late_fetch=values["late_fetch"],
        )
    last_line = _last_line(result)
    if credential.key:
        last_line = last_line.replace(credential.key, "[key]")
    raise RuntimeError(f"Sogni video generation failed: {last_line}")


def fetch_video(profile_home, read_secret, child_env, *, project, dest, wait_s, cli=None, runner=run_child):
    """Collect a video Sogni was still making when ``make_video`` stopped waiting: one ``--result <project>
    --wait`` into ``dest``. For callers outside a chat tool budget (the avatar-map build), so a paid render is
    fetched instead of being left behind or submitted again. Raises LateFetchError when it still is not there."""
    from .late_fetch import run_late_fetch

    credential = resolve(PROVIDER, profile_home, LOCAL_KEY_NAME, read_secret)
    cli = cli or resolve_cli()
    if cli is None:
        raise RuntimeError("Sogni CLI not found (sogni-agent and node must be on PATH)")
    return {"path": run_late_fetch(cli=cli, project=project, dest=dest, wait_s=wait_s,
                                   env=child_env(credential.key), runner=runner)}


# ---------------------------------------------------------------------------------------------------------------
# Scene-card branch (slice 2): Seedream 5.0 Pro Uncensored pictures and Wan 3.0 Enhanced video.
#
# Separate from the identity-edit path above on purpose: the model is named explicitly (the scene card's
# ``engine.model``), references are 1-10 instead of 2, and ``MAX_REFERENCES`` is not touched. Nothing here
# reads ``identity_model`` or ``identity_reference``.
# ---------------------------------------------------------------------------------------------------------------


def scene_picture_settings(cfg, aspect):
    """Only the image settings the scene branch reads -- the identity keys play no part in it."""
    aspect_key = VIDEO_ASPECT.get((aspect or "").strip().lower()) or VIDEO_ASPECT.get((aspect or "").strip())
    if aspect_key is None:
        raise SettingsError(f"aspect_ratio must be one of {', '.join(sorted(set(VIDEO_ASPECT)))}, not {aspect!r}")
    width, height = require(cfg, f"{PREFIX}.sizes.{aspect_key}", list, _is_size)
    wait = require(cfg, PREFIX + ".wait_seconds", int, lambda value: value > 0)
    if wait + 2 * CHILD_GRACE_S > MAX_TOTAL_S:
        raise SettingsError(f"{PREFIX}.wait_seconds must be at most {MAX_TOTAL_S - 2 * CHILD_GRACE_S} seconds "
                            f"so the whole tool call fits in {MAX_TOTAL_S} seconds")
    screenshots_dir = require(cfg, PREFIX + ".screenshots_dir", (str, type(None)), _text_or_null)
    return {"width": width, "height": height, "wait": wait,
            "model": require(cfg, PREFIX + ".model", str, lambda value: bool(value.strip())).strip(),
            "no_filter": require(cfg, PREFIX + ".no_filter", bool),
            "output_dir": require(cfg, PREFIX + ".output_dir", str, lambda value: bool(value.strip())),
            "image_input_dir": require(cfg, PREFIX + ".image_input_dir", str, lambda value: bool(value.strip())),
            "screenshots_dir": screenshots_dir,
            "loras": [(lora["id"].strip(), lora["strength"])
                      for lora in require(cfg, PREFIX + ".loras", list,
                                          lambda value: all(_is_lora(item) for item in value))]}


def scene_video_settings(cfg, aspect):
    """Only the video settings the scene branch reads. No ``t2v_model``: Wan 3 is named explicitly."""
    ratio = scene_engine.WAN_RATIO.get((aspect or "").strip().lower())
    if ratio is None:
        raise SettingsError(f"aspect_ratio must be one of {', '.join(sorted(set(VIDEO_ASPECT)))}, not {aspect!r}")
    wait = require(cfg, VIDEO_PREFIX + ".wait_seconds", int, lambda value: value > 0)
    if wait + 2 * CHILD_GRACE_S > MAX_TOTAL_S:
        raise SettingsError(f"{VIDEO_PREFIX}.wait_seconds must be at most {MAX_TOTAL_S - 2 * CHILD_GRACE_S} seconds "
                            f"so the whole tool call fits in {MAX_TOTAL_S} seconds")
    screenshots_dir = require(cfg, VIDEO_PREFIX + ".screenshots_dir", (str, type(None)), _text_or_null)
    return {"ratio": ratio, "wait": wait,
            "no_filter": require(cfg, VIDEO_PREFIX + ".no_filter", bool),
            "duration": require(cfg, VIDEO_PREFIX + ".duration", int,
                                lambda value: scene_engine.WAN_MIN_SECONDS <= value <= scene_engine.WAN_MAX_SECONDS),
            "output_dir": require(cfg, VIDEO_PREFIX + ".output_dir", str, lambda value: bool(value.strip())),
            "image_input_dir": require(cfg, VIDEO_PREFIX + ".image_input_dir", str, lambda value: bool(value.strip())),
            "screenshots_dir": screenshots_dir,
            "loras": [(lora["id"].strip(), lora["strength"])
                      for lora in require(cfg, VIDEO_PREFIX + ".loras", list,
                                          lambda value: all(_is_lora(item) for item in value))]}


def scene_live(profile_home, environ=None):
    """Refuse a paid Seedream / Wan call unless this profile is allowed to make one (default: not allowed)."""
    allowed, why = scene_engine.live_allowed(profile_home, environ)
    if not allowed:
        raise LiveGateClosed(why)
    return True


def scene_references(values, refs):
    """``[(path, bytes), ...]`` for 0-10 scene references, in the order given. The count is refused before any
    file is opened, and every path still passes the same allowlist and size checks as the identity edit."""
    texts = [text.strip() for text in (refs or ()) if isinstance(text, str) and text.strip()]
    if len(texts) > scene_engine.MAX_SCENE_REFS:
        raise PictureRefused(f"at most {scene_engine.MAX_SCENE_REFS} reference pictures fit one scene; got "
                             f"{len(texts)}. None were dropped, so remove some and ask again")
    roots = [(PREFIX + ".image_input_dir", values["image_input_dir"]),
             (VIDEO_PREFIX + ".image_input_dir", values["image_input_dir"])]
    if values["screenshots_dir"]:
        roots.append((PREFIX + ".screenshots_dir", values["screenshots_dir"]))
    return [_local_reference(text, roots) for text in texts]


def _seedream_size(width, height):
    """Seedream's own output rules: 921,600-4,194,304 total pixels and an aspect ratio up to 16:1."""
    low, high = 921_600, 4_194_304
    total = width * height
    if not low <= total <= high:
        raise PictureRefused(f"Seedream makes images of {low:,}-{high:,} pixels; {width}x{height} is {total:,}")
    if max(width, height) / min(width, height) > 16:
        raise PictureRefused(f"Seedream takes an aspect ratio up to 16:1; {width}x{height} is wider than that")


def make_scene_picture(cfg, profile_home, read_secret, child_env, *, prompt, aspect, refs=(), model=None,
                       width=None, height=None, legend=(), cli=None, runner=run_child, environ=None):
    """One scene-card picture through sogni-agent.

    Any reference -> ``seedream-5-0-pro-uncensored`` (Premium Spark; it takes no LoRAs, seed, steps or negative
    prompt). No reference -> the profile's own ``image_gen.sogni.model`` on her plan. A Sogni 4103 is raised as
    :class:`LikenessRequired` and never retried."""
    scene_live(profile_home, environ)
    values = scene_picture_settings(cfg, aspect)
    prompt, _negative, style_record = _styled(cfg, prompt, kind="picture")
    pictures = scene_references(values, refs)
    chosen = (model or "").strip() or (scene_engine.SEEDREAM if pictures else values["model"])
    width = int(width or values["width"])
    height = int(height or values["height"])
    if chosen == scene_engine.SEEDREAM:
        _seedream_size(width, height)
    elif len(pictures) > MAX_REFERENCES:
        raise PictureRefused(f"at most {MAX_REFERENCES} reference pictures fit one {chosen} picture; got "
                             f"{len(pictures)}")
    credential = resolve(PROVIDER, profile_home, LOCAL_KEY_NAME, read_secret)
    cli = cli or resolve_cli()
    if cli is None:
        raise RuntimeError("the sogni-agent CLI was not found (needs node on PATH and "
                           "npm i -g @sogni-ai/sogni-creative-agent-skill)")
    out = result_path(values["output_dir"], "sogni", "scene", "png")
    env = child_env(credential.key)
    first_window = max(MIN_FOLLOW_UP_S, values["wait"] // 2)
    argv = [*cli, "-q", "-m", chosen, "-w", str(width), "-h", str(height),
            "-t", str(first_window), "-o", out]
    if values["no_filter"]:
        argv.append("--no-filter")
    if chosen != scene_engine.SEEDREAM:
        for lora_id, strength in values["loras"]:
            argv += ["--lora", lora_id, "--lora-strength", str(strength)]
    with tempfile.TemporaryDirectory(prefix="force-media-scene-ref-") as private:
        for copy in _private_copies(private, pictures):
            argv += ["-c", str(copy)]
        argv += ["--", prompt]
        try:
            result = runner(argv, env, first_window + CHILD_GRACE_S)
        except TimeoutError as exc:
            raise _child_stopped(exc, "picture", "Sogni did not finish") from None
    text = f"{result.stdout}\n{result.stderr}"
    if scene_engine.is_likeness(text):
        Path(out).unlink(missing_ok=True)
        raise LikenessRequired(scene_engine.likeness_message(text))
    picture = {"provider": scene_engine.PROVIDER, "model": chosen, "size": f"{width}x{height}",
               "no_filter": values["no_filter"], "references": len(pictures), "legend": list(legend),
               "spark": scene_engine.seedream_spark(width, height, len(pictures)) if chosen == scene_engine.SEEDREAM
               else None, "note": credential.note}
    if _made(result, out):
        picture["path"] = require_result(out)
        picture["sidecar"] = str(sent_recipe.write_sent_recipe(out, sent_recipe.sent_recipe(
            model=chosen,
            loras=[{"id": lora_id, "strength": strength} for lora_id, strength in values["loras"]],
            prompt=prompt,
            size=picture["size"],
            style=style_record,
        )))
        return picture
    Path(out).unlink(missing_ok=True)
    last_line = _last_line(result)
    if credential.key:
        last_line = last_line.replace(credential.key, "[key]")
    raise RuntimeError(f"Sogni scene picture failed: {last_line}")


def make_scene_video(cfg, profile_home, read_secret, child_env, *, prompt, aspect, refs=(), model=None,
                     tier=None, duration=None, cli=None, runner=run_child, environ=None):
    """One scene-card clip through sogni-agent --video.

    ``wan3.0-spicy-video`` (Wan 3.0 Enhanced) renders 2-30 s at 480p / 720p / 1080p with native audio always
    on -- there is no sound flag to set and none is passed. Loose references are up to 10 images (``--workflow
    r2v``); a 4103 is raised as :class:`LikenessRequired` and never retried."""
    scene_live(profile_home, environ)
    values = scene_video_settings(cfg, aspect)
    prompt, _negative, style_record = _styled(cfg, prompt, kind="video")
    pictures = scene_references(values, refs)
    chosen = (model or "").strip() or scene_engine.WAN
    number = scene_engine.WAN_DEFAULT_TIER if tier is None else _wan_tier(tier)
    seconds = values["duration"] if duration is None else _wan_seconds(duration)
    credential = resolve(PROVIDER, profile_home, LOCAL_KEY_NAME, read_secret)
    cli = cli or resolve_cli()
    if cli is None:
        raise RuntimeError("the sogni-agent CLI was not found (needs node on PATH and "
                           "npm i -g @sogni-ai/sogni-creative-agent-skill)")
    out = result_path(values["output_dir"], "sogni", "scene", "mp4")
    env = child_env(credential.key)
    first_window = max(MIN_FOLLOW_UP_S, values["wait"] // 2)
    argv = [*cli, "-q", "--video", "-m", chosen, "--workflow", "r2v" if pictures else "t2v",
            "--target-resolution", str(number), "--wan3-ratio", values["ratio"],
            "--duration", str(seconds), "-t", str(first_window), "-o", out]
    if values["no_filter"]:
        argv.append("--no-filter")
    if chosen != scene_engine.WAN:
        for lora_id, strength in values["loras"]:
            argv += ["--lora", lora_id, "--lora-strength", str(strength)]
    with tempfile.TemporaryDirectory(prefix="force-media-scene-video-ref-") as private:
        for copy in _private_copies(private, pictures):
            argv += ["-c", str(copy)]
        argv += ["--", prompt]
        try:
            result = runner(argv, env, first_window + CHILD_GRACE_S)
        except TimeoutError as exc:
            raise _child_stopped(exc, "video", "Sogni video did not finish") from None
    text = f"{result.stdout}\n{result.stderr}"
    if scene_engine.is_likeness(text):
        Path(out).unlink(missing_ok=True)
        raise LikenessRequired(scene_engine.likeness_message(text))
    clip = {"provider": scene_engine.PROVIDER, "model": chosen, "tier": number, "duration": seconds,
            "ratio": values["ratio"], "no_filter": values["no_filter"],
            "sound": scene_engine.WAN_SOUND_ALWAYS_ON, "references": len(pictures),
            "spark": scene_engine.wan_spark(number, seconds) if chosen == scene_engine.WAN else None,
            "note": credential.note}
    if _made(result, out):
        clip["path"] = require_result(out)
        clip["sidecar"] = str(sent_recipe.write_sent_recipe(out, sent_recipe.sent_recipe(
            model=chosen,
            loras=[{"id": lora_id, "strength": strength} for lora_id, strength in values["loras"]],
            prompt=prompt,
            size=f"{number}p {values['ratio']}",
            duration=seconds,
            style=style_record,
        )))
        return clip
    Path(out).unlink(missing_ok=True)
    last_line = _last_line(result)
    if credential.key:
        last_line = last_line.replace(credential.key, "[key]")
    raise RuntimeError(f"Sogni scene video failed: {last_line}")


def _wan_tier(value):
    """480 / 720 / 1080 (``"720p"`` and ``"720"`` both work). Anything else is refused, not snapped."""
    text = str(value).strip().lower()
    if text.endswith("p"):
        text = text[:-1]
    try:
        tier = int(text)
    except ValueError:
        tier = -1
    if tier not in scene_engine.WAN_TIERS:
        raise SettingsError("the clip resolution must be one of "
                            f"{', '.join(f'{option}p' for option in scene_engine.WAN_TIERS)}, not {value!r}")
    return tier


def _wan_seconds(value):
    try:
        seconds = int(str(value).strip())
    except (TypeError, ValueError):
        seconds = -1
    if not scene_engine.WAN_MIN_SECONDS <= seconds <= scene_engine.WAN_MAX_SECONDS:
        raise SettingsError(f"a Wan 3 clip is {scene_engine.WAN_MIN_SECONDS}-{scene_engine.WAN_MAX_SECONDS} "
                            f"seconds, not {value!r}")
    return seconds
