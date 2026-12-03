"""One rule for every local picture a provider reads (a Sogni reference or video start frame): a prompt-injected
path must not hand a key file or any other local file to a provider, and must not reach the network or a device.
The path is judged from its text first, before any filesystem call: on Windows even resolving a \\\\host\\share path
opens an SMB connection that hands that host the user's login hash."""
import io
import os
import re
import struct
from pathlib import Path

from .settings import SettingsError

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
MAX_IMAGE_BYTES = 20 * 1024 * 1024
# Hermes layout: get_hermes_dir("cache/documents", "document_cache") / "native-inputs"
# (gateway/session_ingress_media.native_inputs_store). Named like other roots in refusal text.
NATIVE_INPUTS_SETTING = "hermes.native-inputs"
_DOC_CACHE_NEW = "cache/documents"
_DOC_CACHE_LEGACY = "document_cache"
_NATIVE_INPUTS = "native-inputs"
# A URL scheme has two or more letters; a Windows drive (C:) has one.
_LINK = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]+):")
# Windows opens these as devices in any folder and with any extension (CON.png is the console).
_DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
                 *(f"{port}{number}" for port in ("COM", "LPT") for number in "123456789\u00b9\u00b2\u00b3")}
# JPEG start-of-frame markers carry the size; C4 (huffman), C8 (reserved) and CC (arithmetic) do not.
_JPEG_FRAMES = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


class PictureRefused(SettingsError):
    pass


def inbound_attachment_root(profile_home):
    """This running profile's chat-attachment folder (Hermes native-inputs). Never another profile's home."""
    home = Path(profile_home)
    try:
        from hermes_constants import get_hermes_dir
        docs = get_hermes_dir(_DOC_CACHE_NEW, _DOC_CACHE_LEGACY, home=home)
    except ImportError:
        legacy = home / _DOC_CACHE_LEGACY
        try:
            use_legacy = legacy.is_dir() and any(legacy.iterdir())
        except OSError:
            use_legacy = False
        docs = legacy if use_legacy else home.joinpath(*_DOC_CACHE_NEW.split("/"))
    return docs / _NATIVE_INPUTS


def inbound_attachment_roots(profile_home):
    """``[(setting, folder)]`` for the running profile's attachments, or empty when no home is known."""
    if not profile_home:
        return []
    return [(NATIVE_INPUTS_SETTING, str(inbound_attachment_root(profile_home)))]


def _normal(text):
    return os.path.normcase(os.path.normpath(text))


def _inside(candidate, folder):
    return candidate.startswith(_normal(folder).rstrip("\\/") + os.sep)


def _within(candidate, roots):
    return any(_inside(candidate, folder) for _, folder in roots)


def within_folder(path_text, folder):
    """The one containment rule, for any local file a plugin resolves (a clip, a still): true only when the
    normalised ``path_text`` sits strictly inside ``folder``, so ``work-evil`` is never inside ``work``."""
    return _inside(_normal(path_text), folder)


def relative_file_text(path_text, folder, *, use):
    """A file named by a manifest, judged from its TEXT alone: it must be relative to ``folder`` (no drive, no
    root), pass the same link, network, stream, device-name and dot-or-space checks as a picture, and stay inside
    ``folder`` once joined. Returns the normalised path; nothing on disk is touched."""
    text = (path_text or "").strip()
    if not text:
        raise PictureRefused(f"the {use} file name is empty")
    _judge_text(text, what="file", use=use)
    path = Path(text)
    if path.is_absolute() or path.drive or path.root:
        raise PictureRefused(f"{text} must be relative to its set folder, like segments/clip.mp4")
    candidate = os.path.normpath(os.path.join(folder, text))
    if ".." in re.split(r"[\\/]", text) or not within_folder(candidate, folder):
        raise PictureRefused(f"{text} must stay inside its set folder")
    return candidate


def _refuse_outside(path_hint, roots, *, use):
    """Names the folder the picture is in and every allowed root; the model must tell the user, not redraw."""
    allowed = " or ".join(f"{name} ({os.path.normpath(folder)})" for name, folder in roots)
    folder = os.path.dirname(os.path.normpath(str(path_hint))) or os.path.normpath(str(path_hint))
    raise PictureRefused(
        f"the picture is under {folder}, which is outside the allowed folders; "
        f"it must be inside {allowed} to be {use}. "
        f"Tell the user this start frame or reference was refused; do not draw or continue the scene without it."
    )


def _judge_text(text, *, what, use):
    """The text checks every local file path gets before any filesystem call: no link, no network or device
    path, no alternate data stream, no Windows device name, no name ending in a dot or space."""
    link = _LINK.match(text)
    if link:
        raise PictureRefused(f"a local {what} path is needed, not a {link.group(1)}: link")
    if text.replace("/", "\\").startswith("\\\\"):
        raise PictureRefused("network and device paths (\\\\host\\share, //host/share, \\\\?\\, \\\\.\\) are refused")
    rest = os.path.splitdrive(text)[1]
    if ":" in rest:
        raise PictureRefused(f"{text} names an alternate data stream; only plain {what} files can be {use}")
    for part in re.split(r"[\\/]", rest):
        if part in ("", ".", ".."):
            continue
        if part.split(".")[0].rstrip(" ").upper() in _DEVICE_NAMES:
            raise PictureRefused(f"{text} names a Windows device ({part}), not a {what}")
        if part != part.rstrip(". "):
            raise PictureRefused(f"{text} ends a name with a dot or space, which Windows reads as another name")


def picture_text(path_text, roots, *, use):
    """Judges the path from its TEXT alone, with no filesystem call, so a refused path never reaches the network,
    a pipe or a device. Returns the normalised absolute path, inside one of ``roots`` (``[(setting, folder)]``); a
    relative path is read from the first folder, never from the process's working folder."""
    text = path_text.strip()
    path = Path(text)
    if not path.is_absolute() and (path.drive or path.root) and not text.replace("/", "\\").startswith("\\\\"):
        if not _LINK.match(text):
            raise PictureRefused(f"{text} is not a full path; give it like C:/Users/... or relative to {roots[0][0]}")
    _judge_text(text, what="picture", use=use)
    candidate = _normal(text if path.is_absolute() else os.path.join(roots[0][1], text))
    if os.path.splitext(candidate)[1].lower() not in IMAGE_TYPES:
        raise PictureRefused(f"only {', '.join(sorted(IMAGE_TYPES))} pictures can be {use}, "
                             f"not {os.path.splitext(text)[1]}")
    if not _within(candidate, roots):
        _refuse_outside(candidate, roots, use=use)
    return candidate


def allowed_picture(path_text, roots, *, use):
    """The text check first; only then the filesystem: resolve (following links and junctions) and check again
    where it really leads. Returns the resolved file; a missing file raises ``FileNotFoundError`` so each caller can
    name what it expected."""
    source = Path(picture_text(path_text, roots, use=use)).resolve()
    resolved_roots = [(name, str(Path(folder).resolve())) for name, folder in roots]
    if not _within(_normal(str(source)), resolved_roots):
        _refuse_outside(source, roots, use=use)
    if source.suffix.lower() not in IMAGE_TYPES:
        raise PictureRefused(f"{path_text} leads to a {source.suffix or 'nameless'} file, not a picture")
    if not source.is_file():
        raise FileNotFoundError(str(source))
    if source.stat().st_size > MAX_IMAGE_BYTES:
        raise PictureRefused(f"the picture is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
    return source


def _png_size(head):
    if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR" and len(head) >= 24:
        return struct.unpack(">II", head[16:24])
    return None


def _webp_size(head):
    if head[:4] != b"RIFF" or head[8:12] != b"WEBP":
        return None
    chunk = head[12:16]
    if chunk == b"VP8X" and len(head) >= 30:
        return int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
    if chunk == b"VP8L" and len(head) >= 25 and head[20] == 0x2F:
        bits = int.from_bytes(head[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 " and len(head) >= 30 and head[23:26] == b"\x9d\x01\x2a":
        width, height = struct.unpack("<HH", head[26:30])
        return width & 0x3FFF, height & 0x3FFF
    return None


def _jpeg_size(handle):
    """Walks the segments with seeks, so large EXIF or ICC blocks before the frame header cost nothing."""
    handle.seek(0)
    if handle.read(2) != b"\xff\xd8":
        return None
    while True:
        marker = handle.read(2)
        if len(marker) < 2 or marker[0] != 0xFF:
            return None
        code = marker[1]
        while code == 0xFF:
            code = (handle.read(1) or b"\xd9")[0]
        if code in (0x01, 0xD8) or 0xD0 <= code <= 0xD7:
            continue
        if code == 0xD9:
            return None
        raw = handle.read(2)
        if len(raw) < 2 or struct.unpack(">H", raw)[0] < 2:
            return None
        length = struct.unpack(">H", raw)[0]
        if code in _JPEG_FRAMES:
            frame = handle.read(5)
            if len(frame) < 5:
                return None
            height, width = struct.unpack(">HH", frame[1:5])
            return width, height
        handle.seek(length - 2, 1)


def _size(handle):
    head = handle.read(32)
    size = _png_size(head) or _webp_size(head) or _jpeg_size(handle)
    return size if size and all(side > 0 for side in size) else None


def picture_size(source):
    """``(width, height)`` from the header (PNG, JPEG, WebP) of a file path or of its bytes, or None when the
    header cannot be read."""
    if isinstance(source, (bytes, bytearray)):
        return _size(io.BytesIO(source))
    with open(source, "rb") as handle:
        return _size(handle)


def read_picture(path):
    """The bytes, read once and capped, so every later check and the provider see the same picture."""
    with open(path, "rb") as handle:
        data = handle.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise PictureRefused(f"the picture is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
    return data


CLIP_TYPES = {".mp4"}


def clip_text(path_text, roots, *, use):
    """Judges the path from its TEXT alone, with no filesystem call, so a refused clip never reaches a pipe
    or a device. Same rules as ``picture_text``; only ``.mp4`` is a clip."""
    text = (path_text or "").strip()
    if not text:
        raise PictureRefused(f"{use} is empty")
    path = Path(text)
    if not path.is_absolute() and (path.drive or path.root) and not text.replace("/", "\\").startswith("\\\\"):
        if not _LINK.match(text):
            raise PictureRefused(f"{text} is not a full path; give it like C:/Users/... or relative to {roots[0][0]}")
    _judge_text(text, what="clip", use=use)
    candidate = _normal(text if path.is_absolute() else os.path.join(roots[0][1], text))
    if os.path.splitext(candidate)[1].lower() not in CLIP_TYPES:
        raise PictureRefused(f"only {', '.join(sorted(CLIP_TYPES))} clips can be {use}, "
                             f"not {os.path.splitext(text)[1] or 'a file with no type'}")
    if not _within(candidate, roots):
        _refuse_outside(candidate, roots, use=use)
    return candidate


def allowed_clip(path_text, roots, *, use):
    """The text check first; only then the filesystem. Missing is FileNotFoundError, not a silent skip."""
    source = Path(clip_text(path_text, roots, use=use)).resolve()
    resolved_roots = [(name, str(Path(folder).resolve())) for name, folder in roots]
    if not _within(_normal(str(source)), resolved_roots):
        _refuse_outside(source, roots, use=use)
    if source.suffix.lower() not in CLIP_TYPES:
        raise PictureRefused(f"{path_text} leads to a {source.suffix or 'nameless'} file, not a clip")
    if not source.is_file():
        raise FileNotFoundError(str(source))
    return source

