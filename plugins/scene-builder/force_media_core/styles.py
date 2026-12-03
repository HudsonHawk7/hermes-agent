"""The one style store. Every render seam asks here. Rule text lives in styles.seed.json only. baseRules is the package layer; a store file cannot switch it off."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .local_pictures import PictureRefused
from .settings import SettingsError

OFF_SETTING = "force_media.active_style"
ROOT_SETTING = "force_media.styles_root"
OFF_LINE = "force_media.active_style is not set"
SCHEMA = "force.style.v1"
SAVED = "saved"
DRAFT = "draft"
_SEED_NAME = "styles.seed.json"


class StyleRefused(PictureRefused):
    """Her own prompt broke a rule. The default message names the word. A base-rule message does not."""

    def __init__(self, style_id, word, message=None):
        self.style_id = style_id
        self.word = word
        if message is None:
            message = f'refused: the active style {style_id} forbids "{word}"'
        super().__init__(message)


def _absolute_root(root):
    if not isinstance(root, (str, Path)) or not os.path.isabs(str(root)):
        raise SettingsError(f"{ROOT_SETTING} must be an absolute path, not {root!r}")
    return Path(root)


def _read_json(path):
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SettingsError(f"cannot read style {path.as_posix()}: {exc}") from None
    if not isinstance(doc, dict):
        raise SettingsError(f"style file {path.as_posix()} is not an object")
    return doc


def seed_document():
    path = Path(__file__).with_name(_SEED_NAME)
    doc = _read_json(path)
    if doc.get("schema") != SCHEMA or not doc.get("id") or not isinstance(doc.get("version"), int):
        raise SettingsError(f"style seed {path.as_posix()} is not {SCHEMA} with an id and version")
    if doc.get("status") != SAVED:
        raise SettingsError(f"style seed {path.as_posix()} status is {doc.get('status')!r}, not {SAVED}")
    return doc


def style_path(root, style_id, version):
    return Path(root) / style_id / f"v{version}.json"


def seed_if_absent(root):
    """Write His Style once. A file already there is left alone, edits and all."""
    root = _absolute_root(root)
    doc = seed_document()
    path = style_path(root, doc["id"], doc["version"])
    if path.is_file():
        return path, False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path, True


def _style_id(doc, what):
    style_id = doc.get("id") if isinstance(doc, dict) else None
    if not isinstance(style_id, str) or not style_id.strip():
        raise SettingsError(f"{what} needs a style id")
    if doc.get("schema") != SCHEMA:
        raise SettingsError(f"{what} needs {SCHEMA}, not {doc.get('schema')!r}")
    return style_id.strip()


def _draft_revision(path):
    name = path.stem
    prefix = "draft-r"
    if not name.startswith(prefix) or not name[len(prefix):].isdigit():
        raise SettingsError(f"draft file {path.as_posix()} is not draft-r<N>.json")
    return int(name[len(prefix):])


def list_styles(root):
    """Every saved version and every draft under the root. Does not pick one."""
    root = _absolute_root(root)
    if not root.is_dir():
        raise SettingsError(f"{ROOT_SETTING} is not a directory: {root.as_posix()}")
    rows = []
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        versions = []
        for path in sorted(folder.glob("v*.json")):
            doc = _read_json(path)
            versions.append({"version": doc.get("version"), "status": doc.get("status"), "path": path.as_posix()})
        drafts = []
        for path in sorted(folder.glob("draft-r*.json")):
            doc = _read_json(path)
            drafts.append({"revision": _draft_revision(path), "status": doc.get("status"), "path": path.as_posix()})
        rows.append({"id": folder.name, "versions": versions, "drafts": drafts})
    return rows


def save_version(root, doc, saved_by):
    """Write the next saved version. Never edits a file that is already there."""
    style_id = _style_id(doc, "save_version")
    if not isinstance(saved_by, str) or not saved_by.strip():
        raise SettingsError("save_version needs savedBy")
    root = _absolute_root(root)
    folder = root / style_id
    existing = [path for path in folder.glob("v*.json") if path.is_file()] if folder.is_dir() else []
    next_version = 1
    based_on = None
    if existing:
        prior_version = None
        for path in existing:
            prior = _read_json(path)
            version = prior.get("version")
            if not isinstance(version, int) or version < 1:
                raise SettingsError(f"style {path.as_posix()} has no version")
            if prior_version is None or version > prior_version:
                prior_version = version
        if not isinstance(prior_version, int):
            raise SettingsError(f"style {style_id} has no version")
        next_version = prior_version + 1
        based_on = {"id": style_id, "version": prior_version}
    path = style_path(root, style_id, next_version)
    if path.is_file():
        raise SettingsError(f"refusing to edit {path.as_posix()} in place")
    out = dict(doc)
    out["schema"] = SCHEMA
    out["id"] = style_id
    out["version"] = next_version
    out["status"] = SAVED
    out["basedOn"] = based_on if based_on is not None else doc.get("basedOn")
    out["savedBy"] = saved_by.strip()
    out["savedAt"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def draft(root, doc, revision=None):
    """Write styles_root/<id>/draft-r<N>.json. A new revision, never an edit of a saved version."""
    style_id = _style_id(doc, "draft")
    root = _absolute_root(root)
    folder = root / style_id
    folder.mkdir(parents=True, exist_ok=True)
    if revision is None:
        taken = [_draft_revision(path) for path in folder.glob("draft-r*.json")]
        revision = (max(taken) + 1) if taken else 1
    if not isinstance(revision, int) or revision < 1:
        raise SettingsError(f"draft revision must be a positive int, not {revision!r}")
    path = folder / f"draft-r{revision}.json"
    if path.is_file():
        raise SettingsError(f"refusing to edit {path.as_posix()} in place")
    out = dict(doc)
    out["schema"] = SCHEMA
    out["id"] = style_id
    out["status"] = DRAFT
    out["revision"] = revision
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _section(cfg):
    if not isinstance(cfg, dict):
        return {}
    section = cfg.get("force_media")
    return section if isinstance(section, dict) else {}


def active_id(cfg):
    """None means the style is off. A blank or non-string value is a loud error, not off."""
    section = _section(cfg)
    if "active_style" not in section or section["active_style"] is None:
        return None
    value = section["active_style"]
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{OFF_SETTING} must be a style id or null, not {value!r}")
    return value.strip()


def styles_root(cfg):
    section = _section(cfg)
    value = section.get("styles_root")
    if not isinstance(value, str) or not value.strip() or not os.path.isabs(value):
        raise SettingsError(f"{ROOT_SETTING} must be an absolute path, not {value!r}")
    root = Path(value)
    if not root.is_dir():
        raise SettingsError(f"{ROOT_SETTING} is not a directory: {root.as_posix()}")
    return root


def saved_version_map(folder, style_id):
    """Every saved vN.json, keyed by version. A bad file or two files for one version is an error."""
    found = {}
    for path in folder.glob("v*.json"):
        if not path.is_file():
            continue
        doc = _read_json(path)
        if doc.get("schema") != SCHEMA:
            raise SettingsError(f"style file {path.as_posix()} is not {SCHEMA}")
        if doc.get("id") != style_id:
            raise SettingsError(f"style file {path.as_posix()} is not {style_id!r}")
        version = doc.get("version")
        if not isinstance(version, int) or version < 1:
            raise SettingsError(f"style file {path.as_posix()} has no version")
        if doc.get("status") != SAVED:
            raise SettingsError(f"style {style_id} v{version} status is {doc.get('status')!r}, not {SAVED}")
        if version in found:
            raise SettingsError(f"style {style_id} has two files for v{version}")
        found[version] = (path, doc)
    return found


def load_active(cfg):
    """The active style, or (None, off-record) when the setting is unset. Latest saved version wins."""
    style_id = active_id(cfg)
    if style_id is None:
        return None, {"off": OFF_LINE}
    root = styles_root(cfg)
    folder = root / style_id
    if not folder.is_dir():
        raise SettingsError(f"{OFF_SETTING} {style_id!r} has no folder at {folder.as_posix()}")
    found = saved_version_map(folder, style_id)
    if not found:
        raise SettingsError(f"{OFF_SETTING} {style_id!r} has no style file under {folder.as_posix()}")
    version = max(found)
    _path, doc = found[version]
    return doc, {"id": style_id, "version": version}


def _untouched_seed_refuse(words, style_id):
    """True only for the shipped string list, still on disk because seed_if_absent does not rewrite it.

    A shorter or different list is an edit. Those strings stay kind both, so a chip forbid still blocks.
    """
    if style_id != "his-style" or not isinstance(words, list):
        return False
    texts = []
    for item in words:
        if not isinstance(item, str) or not item.strip():
            return False
        texts.append(item.strip().lower())
    return frozenset(texts) == _seed_video_refuse(style_id)


def _seed_video_refuse(style_id):
    """Words the shipped his-style marks as clip motion."""
    if style_id != "his-style":
        return frozenset()
    texts = set()
    for item in seed_document().get("refuseWords") or []:
        text = item.get("text") if isinstance(item, dict) else item
        kind = item.get("kind") if isinstance(item, dict) else "video"
        if kind == "video" and isinstance(text, str) and text.strip():
            texts.add(text.strip().lower())
    return frozenset(texts)


def _refuse_rows(style):
    words = style.get("refuseWords") if isinstance(style, dict) else None
    if not isinstance(words, list):
        return []
    seeded = _untouched_seed_refuse(words, style.get("id"))
    rows = []
    for item in words:
        if isinstance(item, str) and item.strip():
            text = item.strip()
            kind = "video" if seeded else "both"
            rows.append({"kind": kind, "text": text})
            continue
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        kind = item.get("kind") or "both"
        if kind not in ("picture", "video", "both"):
            raise SettingsError(f"a refuse word kind must be picture, video, or both, not {kind!r}")
        rows.append({"kind": kind, "text": text.strip()})
    return rows


def _refuse_scope(kind):
    text = str(kind or "").strip()
    if text == "animate":
        return "video"
    return text or None


def matched_refuse_word(prompt, style, kind=None):
    text = prompt or ""
    scope = _refuse_scope(kind)
    rows = sorted(_refuse_rows(style), key=lambda row: len(row["text"]), reverse=True)
    for row in rows:
        if not _line_applies(row, scope):
            continue
        word = row["text"]
        if re.search(r"\b" + re.escape(word) + r"\b", text, re.IGNORECASE):
            return word
    return None


def refuse(prompt, style, kind=None):
    word = matched_refuse_word(prompt, style, kind=kind)
    if word:
        raise StyleRefused(style.get("id") or "style", word)


def _own_lines(style):
    lines = []
    always = style.get("always") or []
    if isinstance(always, list):
        for row in always:
            line = row.get("text") if isinstance(row, dict) else None
            if isinstance(line, str) and line.strip():
                lines.append(line.strip())
    avoid = [item.strip() for item in (style.get("avoid") or []) if isinstance(item, str) and item.strip()]
    if avoid:
        lines.append("Avoid: " + ", ".join(avoid))
    return lines


def caller_text(prompt, style):
    """The prompt with this style's own lines removed, so a second apply does not refuse its own words."""
    text = prompt or ""
    if isinstance(style, dict):
        for line in _own_lines(style):
            text = re.sub(re.escape(line), " ", text, flags=re.IGNORECASE)
    return text


_FILLER = r"(?:a|an|the|any|her|his|their|some)"
_KINDS = ("picture", "video", "both")
_VARIANTS = ("idle", "call", "scene")
_IDLE_CALL = frozenset({"idle", "call"})
_BASE_KEYS = (
    "id", "version", "words", "rewrite", "negationRefuse", "negations",
    "fluidOnHer", "penisTerms", "named", "picture", "video",
)


def package_base_rules():
    """The versioned base layer every install carries. Read from the package seed, never the store."""
    doc = seed_document()
    rules = doc.get("baseRules")
    if not isinstance(rules, dict):
        raise SettingsError("styles.seed.json baseRules is missing")
    for key in _BASE_KEYS:
        if key not in rules:
            raise SettingsError(f"styles.seed.json baseRules.{key} is missing")
    if not isinstance(rules["id"], str) or not rules["id"].strip():
        raise SettingsError("styles.seed.json baseRules.id is empty")
    if not isinstance(rules["version"], int) or rules["version"] < 1:
        raise SettingsError("styles.seed.json baseRules.version is not a positive int")
    for key in ("words", "rewrite", "negationRefuse"):
        if not isinstance(rules[key], str) or not rules[key].strip():
            raise SettingsError(f"styles.seed.json baseRules.{key} is empty")
    for key in ("negations", "fluidOnHer", "penisTerms", "named"):
        phrases = rules[key]
        if not isinstance(phrases, list) or not phrases:
            raise SettingsError(f"styles.seed.json baseRules.{key} is empty")
        if any(not isinstance(item, str) or not item.strip() for item in phrases):
            raise SettingsError(f"styles.seed.json baseRules.{key} has a blank phrase")
    for key in ("picture", "video"):
        block = rules[key]
        if not isinstance(block, dict) or not isinstance(block.get("always"), list):
            raise SettingsError(f"styles.seed.json baseRules.{key}.always is missing")
    return rules


def apply_base(prompt, kind, *, variant=None):
    """Scan her text, then append this kind's lines. Returns (text, {id, version}).

    variant idle/call drops scene-multi lines (one person on a call). scene and unset keep them.
    """
    variant = _variant(variant)
    if kind not in ("picture", "video"):
        raise SettingsError(f"base rules kind must be picture or video, not {kind!r}")
    rules = package_base_rules()
    text = prompt or ""
    _refuse_negated(text, rules)
    _refuse_fluid_without_penis(text, rules)
    for line in _base_lines(rules, kind, variant):
        if _line_names_unwanted(line, _named_patterns(rules)):
            raise SettingsError(f"a base rule line names a thing he does not want: {line}")
        if line.lower() not in text.lower():
            text = f"{text.rstrip().rstrip('.')}. {line}" if text.strip() else line
    return text, {"id": rules["id"], "version": rules["version"]}


def _refuse_negated(text, rules):
    for phrase in rules["named"]:
        if _negation_regex(rules["negations"], phrase).search(text):
            raise StyleRefused(rules["id"], phrase, f'refused: {rules["negationRefuse"]}')


def _refuse_fluid_without_penis(text, rules):
    fluid = _positive_term(text, rules["fluidOnHer"], rules["negations"])
    if fluid is None:
        return
    if _positive_term(text, rules["penisTerms"], rules["negations"]) is None:
        raise StyleRefused(rules["id"], fluid, f'refused: {rules["words"]}. {rules["rewrite"]}')


def _variant(variant):
    if variant is None:
        return None
    if not isinstance(variant, str) or variant.strip() not in _VARIANTS:
        raise SettingsError(f"base rules variant must be idle, call, or scene, not {variant!r}")
    return variant.strip()


def _scene_multi_texts():
    found = set()
    for kind in ("picture", "video"):
        for row in package_base_rules()[kind]["always"]:
            if isinstance(row, dict) and row.get("when") == "scene-multi":
                text = row.get("text")
                if isinstance(text, str) and text.strip():
                    found.add(text.strip().lower())
    return found


def _when_applies(row, variant):
    if not isinstance(row, dict):
        return True
    when = row.get("when")
    text = row.get("text")
    key = text.strip().lower() if isinstance(text, str) else ""
    if when is None and key in _scene_multi_texts():
        when = "scene-multi"
    if when is None or when == "always":
        return True
    if when == "scene-multi":
        return variant not in _IDLE_CALL
    raise SettingsError(f"an always line when must be always or scene-multi, not {when!r}")


def _base_lines(rules, kind, variant=None):
    lines = []
    for row in rules[kind]["always"]:
        line = row.get("text") if isinstance(row, dict) else None
        if not isinstance(line, str) or not line.strip():
            raise SettingsError(f"baseRules.{kind} has an always line with no text")
        if not _when_applies(row, variant):
            continue
        lines.append(line.strip())
    return lines


def _named_patterns(rules=None):
    rules = package_base_rules() if rules is None else rules
    return [_phrase_regex(phrase) for phrase in rules["named"]]


def _phrase_regex(phrase):
    parts = r"\s+".join(re.escape(part) for part in phrase.strip().split())
    return re.compile(rf"\b{parts}\b", re.IGNORECASE)


def _negation_regex(negations, phrase):
    neg = "|".join(re.escape(item.strip()) for item in sorted(negations, key=len, reverse=True))
    parts = r"\s+".join(re.escape(part) for part in phrase.strip().split())
    return re.compile(rf"\b(?:{neg})(?:\s+{_FILLER})?\s+{parts}\b", re.IGNORECASE)


def _positive_term(text, phrases, negations):
    for phrase in sorted(phrases, key=len, reverse=True):
        for match in _phrase_regex(phrase).finditer(text):
            if not _preceded_by_negation(text, match.start(), negations):
                return phrase
    return None


def _preceded_by_negation(text, start, negations):
    window = text[max(0, start - 48):start]
    neg = "|".join(re.escape(item.strip()) for item in sorted(negations, key=len, reverse=True))
    return re.search(rf"\b(?:{neg})(?:\s+{_FILLER})?\s+$", window, re.IGNORECASE) is not None


def _line_applies(row, kind, variant=None):
    if not isinstance(row, dict):
        return True
    if not _when_applies(row, variant):
        return False
    line_kind = row.get("kind")
    if line_kind is None:
        return True
    if line_kind not in _KINDS:
        raise SettingsError(f"an always line kind must be picture, video, or both, not {line_kind!r}")
    if kind is None or line_kind == "both":
        return True
    return line_kind == kind


def _line_names_unwanted(line, patterns):
    return any(pattern.search(line) for pattern in patterns)


def apply_style(prompt, style, engine_caps, kind=None, *, variant=None):
    """Append always lines for this kind. Never name an unwanted thing on a prompt-only engine."""
    variant = _variant(variant)
    if not isinstance(style, dict):
        raise SettingsError("apply_style needs a style object")
    refuse(caller_text(prompt, style), style, kind=kind)
    caps = engine_caps if isinstance(engine_caps, dict) else {}
    supports_negative = bool(caps.get("supports_negative_prompt"))
    text = (prompt or "").rstrip()
    always = style.get("always") or []
    if not isinstance(always, list) or not always:
        raise SettingsError(f"style {style.get('id')} has no always lines")
    named = _named_patterns()
    for row in always:
        if not _line_applies(row, kind, variant):
            continue
        line = row.get("text") if isinstance(row, dict) else None
        if not isinstance(line, str) or not line.strip():
            raise SettingsError(f"style {style.get('id')} has an always line with no text")
        line = line.strip()
        if _line_names_unwanted(line, named):
            continue
        if line.lower() not in text.lower():
            text = f"{text}. {line}" if text else line
    avoid = [item.strip() for item in (style.get("avoid") or []) if isinstance(item, str) and item.strip()]
    if avoid and supports_negative:
        return text, ", ".join(avoid)
    return text, None
