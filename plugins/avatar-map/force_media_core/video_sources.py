"""Resolve video_generate's start picture from this chat, not from a path the model invented."""
import os
import re
import sqlite3
from pathlib import Path

from .local_pictures import IMAGE_TYPES
from .local_pictures import PictureRefused
from .local_pictures import allowed_picture
from .local_pictures import inbound_attachment_root

LAST_PICTURE = "last_picture"
LAST_CLIP_FRAME = "last_clip_frame"
SOURCE_TOKENS = frozenset({LAST_PICTURE, LAST_CLIP_FRAME})
KIND_SESSION = "latest picture in this session"
KIND_ATTACHMENT = "attachment just sent"
KIND_FRAME = "last frame of the last clip"
FRAME_NAME = "last-clip-frame.png"
MAX_SESSION_PICTURES = 5
SCHEMA_DESCRIPTION = (
    "Start picture for this video. Pass last_picture for the last picture in this chat "
    "(the latest picture in this session, or the attachment just sent). "
    "Pass last_clip_frame to continue from the last frame of the last clip. "
    "Or pass one exact path this tool already listed. "
    "Do not invent a path. Do not set image_url or continue_from at the same time. "
    "A missing path is not a render: the error lists the real paths."
)
_IMAGE_PATH = re.compile(
    r"[A-Za-z]:[\\/](?:[^\\/:*?\"<>|\r\n]+[\\/])*[^\\/:*?\"<>|\r\n ]+\.(?:png|jpe?g|webp)",
    re.IGNORECASE,
)


class SourceMissing(Exception):
    """The asked source is not a real picture. Nothing was sent to render."""

    def __init__(self, asked, candidates):
        self.asked = asked
        self.candidates = list(candidates)
        super().__init__(format_missing(asked, self.candidates))


def format_missing(asked, candidates):
    lines = [f"source {asked!r} is not a usable picture. This was not a render."]
    if not candidates:
        lines.append("No real sources are available in this session yet.")
    else:
        lines.append("Real sources, exact paths:")
        for item in candidates:
            lines.append(f"- {item['kind']}: {item['path']}")
    lines.append(
        "Pass source=last_picture, source=last_clip_frame, or one of those paths. Do not invent a path."
    )
    return "\n".join(lines)


def list_candidates(*, image_dir=None, attachment_dir=None, video_dir=None, image_input_dir=None,
                    session_pictures=None, extractor=None, profile_home=None, include_frame=True):
    """Pictures this call may use. Session pictures, the newest attachment, and the last clip's frame."""
    _ = image_dir
    if session_pictures is None and profile_home is not None:
        session_pictures = read_session_pictures(profile_home)
    found = []
    for path in _newest(_existing(session_pictures or []))[:MAX_SESSION_PICTURES]:
        found.append({"kind": KIND_SESSION, "path": str(path)})
    attachments = _images_under(attachment_dir)
    if attachments:
        found.append({"kind": KIND_ATTACHMENT, "path": str(attachments[0])})
    if include_frame:
        frame = _last_clip_frame(video_dir, image_input_dir, extractor)
        if frame is not None:
            found.append({"kind": KIND_FRAME, "path": str(frame)})
    return found


def resolve_source(source, *, candidates, roots):
    """Turn last_picture, last_clip_frame, or a listed path into one real file. A miss names the real ones."""
    asked = source.strip() if isinstance(source, str) else ""
    if not asked:
        raise SourceMissing(source, candidates)
    if asked == LAST_PICTURE:
        return _pick(candidates, (KIND_SESSION, KIND_ATTACHMENT), asked)
    if asked == LAST_CLIP_FRAME:
        return _pick(candidates, (KIND_FRAME,), asked)
    listed = _match_listed(asked, candidates)
    if listed is not None:
        return listed
    try:
        return allowed_picture(asked, roots, use="the start picture")
    except (FileNotFoundError, PictureRefused):
        raise SourceMissing(asked, candidates) from None


def resolve_from_profile(source, cfg, profile_home, *, session_pictures=None, extractor=None):
    """Plugin entry: list this profile's real sources, then resolve. Raises SourceMissing before any render."""
    home = Path(profile_home)
    video = _section(cfg, "video_gen", "sogni")
    image = _section(cfg, "image_gen", "sogni")
    attachment = inbound_attachment_root(home)
    pictures = session_pictures if session_pictures is not None else read_session_pictures(home)
    asked = source.strip() if isinstance(source, str) else ""
    frame_now = asked == LAST_CLIP_FRAME

    def listed(include_frame):
        return list_candidates(
            image_dir=_text(image, "output_dir"),
            attachment_dir=attachment,
            video_dir=_text(video, "output_dir"),
            image_input_dir=_text(video, "image_input_dir"),
            session_pictures=pictures,
            extractor=extractor if extractor is not None else default_extractor,
            profile_home=home,
            include_frame=include_frame,
        )

    roots = []
    for _name, section, key in (
        ("video_gen.sogni.image_input_dir", video, "image_input_dir"),
        ("video_gen.sogni.screenshots_dir", video, "screenshots_dir"),
        ("image_gen.sogni.output_dir", image, "output_dir"),
    ):
        folder = _text(section, key)
        if folder:
            roots.append((_name, folder))
    if attachment is not None:
        roots.append(("hermes.native-inputs", str(attachment)))
    try:
        return resolve_source(source, candidates=listed(frame_now), roots=roots)
    except SourceMissing:
        if frame_now:
            raise
        raise SourceMissing(asked or source, listed(True)) from None


def read_session_pictures(profile_home, session_id=None):
    """Picture paths named in this session's tool results. The message text is never returned."""
    if session_id is None:
        session_id = _current_session_id()
    db = Path(profile_home) / "state.db"
    if not session_id or not db.is_file():
        return []
    try:
        con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
        try:
            rows = con.execute(
                "select content from messages where session_id = ? and active = 1 "
                "order by timestamp desc limit 40",
                (session_id,),
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []
    found = []
    for (content,) in rows:
        if not isinstance(content, str):
            continue
        for match in _IMAGE_PATH.findall(content):
            path = Path(match)
            if path.suffix.lower() in IMAGE_TYPES and path.is_file():
                found.append(path.resolve())
    return _newest(found)[:MAX_SESSION_PICTURES]


def default_extractor(clip, dest):
    """Extract the last frame through sogni-agent. Not a render."""
    from .jobs import run_child
    from .sogni import resolve_cli
    from .video_clips import extract_last_frame

    cli = resolve_cli()
    if cli is None:
        raise RuntimeError("the sogni-agent CLI was not found")
    return extract_last_frame(cli, run_child, os.environ, clip, dest)


def _pick(candidates, kinds, asked):
    for kind in kinds:
        for item in candidates:
            if item["kind"] == kind:
                return Path(item["path"])
    raise SourceMissing(asked, candidates)


def _match_listed(source, candidates):
    raw = _key(source)
    try:
        wanted = _key(Path(source).resolve()) if Path(source).is_file() else None
    except OSError:
        wanted = None
    for item in candidates:
        if _key(item["path"]) in {raw, wanted}:
            return Path(item["path"])
    return None


def _last_clip_frame(video_dir, image_input_dir, extractor):
    if not video_dir or not image_input_dir:
        return None
    clips = [path.resolve() for path in Path(video_dir).rglob("*.mp4") if path.is_file()]
    clips = [path for path in clips if _inside(path, video_dir)]
    if not clips:
        return None
    clip = max(clips, key=lambda path: path.stat().st_mtime)
    dest = Path(image_input_dir) / FRAME_NAME
    try:
        written = (extractor or default_extractor)(clip, dest)
    except (OSError, RuntimeError):
        return None
    frame = Path(written).resolve()
    if not frame.is_file() or not _inside(frame, image_input_dir):
        return None
    return frame


def _images_under(folder):
    if not folder:
        return []
    root = Path(folder)
    if not root.is_dir():
        return []
    found = []
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in IMAGE_TYPES:
            resolved = path.resolve()
            if _inside(resolved, root):
                found.append(resolved)
    return _newest(found)


def _existing(paths):
    found = []
    for path in paths:
        resolved = Path(path).resolve()
        if resolved.is_file() and resolved.suffix.lower() in IMAGE_TYPES:
            found.append(resolved)
    return found


def _newest(paths):
    unique = list({_key(path): path for path in paths}.values())
    return sorted(unique, key=lambda path: path.stat().st_mtime, reverse=True)


def _inside(path, folder):
    try:
        path.resolve().relative_to(Path(folder).resolve())
    except (OSError, ValueError):
        return False
    return True


def _key(path):
    return os.path.normcase(os.path.normpath(str(path)))


def _section(cfg, *keys):
    node = cfg if isinstance(cfg, dict) else {}
    for key in keys:
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else {}


def _text(section, key):
    value = section.get(key) if isinstance(section, dict) else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _current_session_id():
    try:
        from gateway.session_context import get_session_env
    except ImportError:
        return ""
    return get_session_env("HERMES_SESSION_ID") or ""
