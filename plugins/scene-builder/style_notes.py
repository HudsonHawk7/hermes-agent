"""Turn style notes into a rule diff. No files. No prices."""

from __future__ import annotations

import copy
import re

from .errors import SceneBuilderError

MINUS = "−"
LOOK_WORDS = ("photoreal", "cinematic", "anime", "glow", "sketch", "real")
_SKIP = re.compile(r"^(style notes for |call style_draft )", re.I)


def _texts(doc, key):
    if key == "always":
        return [
            row["text"]
            for row in (doc or {}).get("always") or []
            if isinstance(row, dict) and isinstance(row.get("text"), str) and row["text"]
        ]
    out = []
    for item in (doc or {}).get(key) or []:
        if isinstance(item, str) and item:
            out.append(item)
        elif isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"]:
            out.append(item["text"])
    return out


def diff_lines(before, after):
    lines = []
    for key, label in (("always", None), ("avoid", "avoid"), ("refuseWords", "refuse")):
        old = _texts(before, key)
        new = _texts(after, key)
        prefix = f"{label}: " if label else ""
        for text in new:
            if text not in old:
                lines.append(f"+ {prefix}{text}")
        for text in old:
            if text not in new:
                lines.append(f"{MINUS} {prefix}{text}")
    if (before or {}).get("look") != (after or {}).get("look") and (after or {}).get("look"):
        lines.append(f"~ look: {(before or {}).get('look')} → {(after or {}).get('look')}")
    return lines


def _add_always(doc, text, source):
    text = (text or "").strip()
    if not text:
        return False
    rows = doc.setdefault("always", [])
    if any(isinstance(row, dict) and row.get("text") == text for row in rows):
        return False
    rows.append({"text": text, "source": source})
    return True


def _add_phrase(doc, key, text):
    text = (text or "").strip()
    if not text:
        return False
    rows = doc.setdefault(key, [])
    if text in rows:
        return False
    rows.append(text)
    return True


def _remove_line(doc, text):
    needle = (text or "").strip().lower()
    if not needle:
        return False
    changed = False
    kept = []
    for row in doc.get("always") or []:
        if isinstance(row, dict) and needle in (row.get("text") or "").lower():
            changed = True
            continue
        kept.append(row)
    doc["always"] = kept
    for key in ("avoid", "refuseWords"):
        next_rows = []
        for item in doc.get(key) or []:
            if isinstance(item, str) and needle in item.lower():
                changed = True
                continue
            next_rows.append(item)
        doc[key] = next_rows
    return changed


def _chips(doc, key, raw):
    changed = False
    for part in (raw or "").split(","):
        if key == "always":
            changed = _add_always(doc, part, "feedback") or changed
        else:
            changed = _add_phrase(doc, key, part) or changed
    return changed


def apply_notes(doc, notes):
    out = copy.deepcopy(doc)
    changed = False
    structured = False
    for line in (notes or "").splitlines():
        raw = line.strip()
        if not raw or _SKIP.match(raw):
            continue
        if raw.startswith("+ "):
            changed = _add_always(out, raw[2:], "notes") or changed
            structured = True
            continue
        if raw.startswith("- ") or raw.startswith(f"{MINUS} "):
            changed = _remove_line(out, raw[2:]) or changed
            structured = True
            continue
        lower = raw.lower()
        if lower.startswith("avoid:"):
            changed = _add_phrase(out, "avoid", raw.split(":", 1)[1]) or changed
            structured = True
            continue
        if lower.startswith("refuse:"):
            changed = _add_phrase(out, "refuseWords", raw.split(":", 1)[1]) or changed
            structured = True
            continue
        mark = "—" if "—" in raw else (" - " if " - " in raw else None)
        if mark and (": down" in lower or lower.startswith("down")):
            changed = _chips(out, "avoid", raw.split(mark, 1)[1]) or changed
            structured = True
            continue
        if mark and ": up" in lower and "down" not in lower:
            changed = _chips(out, "always", raw.split(mark, 1)[1]) or changed
            structured = True
            continue
    for word in LOOK_WORDS:
        if re.search(rf"\b{word}\b", notes or "", re.I):
            if out.get("look") != word:
                out["look"] = word
                changed = True
            break
    if not structured:
        changed = _add_always(out, " ".join((notes or "").split()), "notes") or changed
    if not changed:
        raise SceneBuilderError(400, "notes did not change the draft", field="notes")
    return out
