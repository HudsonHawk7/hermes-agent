"""Git Bash path conversion for native Windows programs.

Hermes hands agents POSIX spellings of real folders (``/s/ForceAgents/x``,
``/c/Users/judso``, ``/tmp``) because it talks to them through Git Bash, and
bash resolves those itself. A *native* program (``python.exe``, ``git.exe``,
``tar.exe``) does not: Windows reads ``/s/ForceAgents/x`` as
``\\s\\ForceAgents\\x`` on whatever drive it was started from, which is how
``S:\\s``, ``C:\\s``, ``C:\\c`` and ``C:\\tmp`` appear on disk.

Git Bash already converts such arguments before a native program sees them. The
old blanket ``MSYS_NO_PATHCONV=1`` / ``MSYS2_ARG_CONV_EXCL=*`` in the child env
turned that conversion off for *every* command, to stop Git Bash rewriting the
slash flags of Windows tools (``tasklist /FO`` became ``C:/.../git/FO``;
#56700, #56147).

This module keeps conversion on and switches it off only on the command line
that actually invokes one of those slash-switch tools. The env assignment is
per-command, so it dies with that command and never leaks into the session.
"""

from __future__ import annotations

import re

# Windows tools whose switches are spelled with a forward slash. Git Bash treats
# ``/FO`` as a path and rewrites it before the tool sees it.
SLASH_SWITCH_TOOLS = frozenset(
    {
        "at",
        "bitsadmin",
        "cacls",
        "certutil",
        "chcp",
        "cmd",
        "cmd.exe",
        "diskpart",
        "findstr",
        "forfiles",
        "icacls",
        "net",
        "netsh",
        "netstat",
        "openfiles",
        "rasdial",
        "reg",
        "robocopy",
        "route",
        "sc",
        "schtasks",
        "sc.exe",
        "shutdown",
        "takeown",
        "taskkill",
        "tasklist",
        "taskmgr",
        "tscon",
        "wevtutil",
        "where",
        "whoami",
        "wmic",
    }
)

_QUOTE_CHARS = "'\""
# Bare tokens that can open a command position before the real command word.
# A brace group, a subshell, and pipeline-not bang all sit in front of the
# tool name; ``lstrip("(")`` alone never reached them.
_STRUCTURAL_OPENERS = frozenset("{(!")


def _split_segments(cmd: str) -> list[tuple[int, int]]:
    """Split at unquoted ``;``, ``&``, ``|`` and backslash escapes.

    Shell operators inside quotes are literal text, not separators.
    """
    spans: list[tuple[int, int]] = []
    start = 0
    quote = ""
    escaped = False
    for i, ch in enumerate(cmd):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote != "'":
            escaped = True
            continue
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in _QUOTE_CHARS:
            quote = ch
            continue
        if ch in ";&|\n":
            spans.append((start, i))
            start = i + 1
    spans.append((start, len(cmd)))
    return spans


def _split_structural_prefix(segment: str) -> tuple[str, str]:
    """Split leading whitespace and bare ``{`` ``(`` ``!`` from a segment.

    Bash command position can open with a brace group, a subshell, or a
    pipeline-not bang before the real command word. The conversion opt-out
    must sit on that word — ``VAR=1 { cmd; }`` is a syntax error, and a
    first-word lookup that stops at ``{`` or ``!`` leaves ``tasklist /FO``
    unguarded inside ``{ tasklist /FO; }`` and after ``_rewrite_compound_background``
    turns ``A && B &`` into ``A && { B & }``.
    """
    i = 0
    n = len(segment)
    while i < n and segment[i] in " \t":
        i += 1
    progressed = True
    while progressed and i < n:
        progressed = False
        if segment[i] in _STRUCTURAL_OPENERS:
            i += 1
            progressed = True
            while i < n and segment[i] in " \t":
                i += 1
    return segment[:i], segment[i:]


def _first_word(segment: str) -> str | None:
    """The command word of a segment, or None for assignments-only text.

    Skips a leading brace group / subshell / bang opener, then strips a
    leading environment assignment (``FOO=bar``) so
    ``MSYS_NO_PATHCONV=1 tasklist`` and ``{ tasklist ...; }`` are still
    recognised as invoking tasklist.
    """
    _, text = _split_structural_prefix(segment)
    if not text:
        return None
    m = re.match(r"(?:\w+=\S*\s+)*([^\s;|&]+)", text)
    if not m:
        return None
    return m.group(1).strip("\"'").lower()


def tool_needs_guard(segment: str) -> bool:
    """True when this segment invokes a slash-switch Windows tool."""
    word = _first_word(segment)
    if not word:
        return False
    base = word.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")
    return base in SLASH_SWITCH_TOOLS


def _segment_has_slash_flag(segment: str) -> bool:
    """True when a segment carries a ``/X`` style switch outside quotes."""
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "", segment)
    return re.search(r"(^|\s)/(?:[A-Za-z?][\w:-]*)(?=\s|$|[;&|])", text) is not None


_GUARD = "MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=* "


def _guarded(segment: str) -> str:
    """Put the per-command conversion opt-out on the command word.

    Keeps any leading ``{`` / ``(`` / ``!`` in place so the shell still sees a
    valid brace group or bang, and so ``VAR=1`` rides the tool rather than the
    group opener.
    """
    prefix, rest = _split_structural_prefix(segment)
    if not rest:
        return segment
    return f"{prefix}{_GUARD}{rest}"


def _already_guarded(segment: str) -> bool:
    _, rest = _split_structural_prefix(segment)
    return rest.startswith("MSYS_NO_PATHCONV=")


def _match_close(text: str, open_idx: int, open_ch: str, close_ch: str) -> int | None:
    """Index of the closer matching ``text[open_idx]``, or None."""
    depth = 0
    quote = ""
    escaped = False
    for i in range(open_idx, len(text)):
        ch = text[i]
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote != "'":
            escaped = True
            continue
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in _QUOTE_CHARS:
            quote = ch
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return None


def _match_backtick(text: str, start: int) -> int | None:
    i = start
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            i += 2
            continue
        if text[i] == "`":
            return i
        i += 1
    return None


def _rewrite_substitutions(command: str, depth: int) -> str:
    """Guard a slash-switch tool inside an unquoted or double-quoted ``$(...)`` or backtick.

    An env prefix outside the substitution does not apply to the command inside
    it, so the opt-out has to ride the inner command line. Single quotes stay
    literal (``grep -rn '$(tasklist /FO)'`` must not change).
    """
    if depth > 8 or ("$(" not in command and "`" not in command):
        return command
    out: list[str] = []
    i = 0
    n = len(command)
    quote = ""
    escaped = False
    while i < n:
        ch = command[i]
        if escaped:
            out.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and quote != "'":
            out.append(ch)
            escaped = True
            i += 1
            continue
        if quote == "'":
            out.append(ch)
            if ch == "'":
                quote = ""
            i += 1
            continue
        if quote == '"':
            if ch == '"':
                out.append(ch)
                quote = ""
                i += 1
                continue
        elif ch in _QUOTE_CHARS:
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "$" and i + 1 < n and command[i + 1] == "(" and not (
            i + 2 < n and command[i + 2] == "("
        ):
            end = _match_close(command, i + 1, "(", ")")
            if end is None:
                out.append(ch)
                i += 1
                continue
            inner = guard_slash_switch_commands(command[i + 2:end], _depth=depth + 1)
            out.append("$(")
            out.append(inner)
            out.append(")")
            i = end + 1
            continue
        if ch == "`":
            end = _match_backtick(command, i + 1)
            if end is None:
                out.append(ch)
                i += 1
                continue
            inner = guard_slash_switch_commands(command[i + 1:end], _depth=depth + 1)
            out.append("`")
            out.append(inner)
            out.append("`")
            i = end + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def guard_slash_switch_commands(command: str, *, _depth: int = 0) -> str:
    """Prefix each slash-switch command line with its conversion opt-out.

    A plain command is returned unchanged, so its POSIX arguments still convert
    the way Git Bash means them to. A command that invokes ``tasklist /FO``,
    ``tasklist.exe /FO``, ``net stop /y`` or ``cmd /c`` is returned with the
    opt-out on that segment only, which is what keeps #56700 / #56147 fixed.
    The same tools stay guarded inside ``{ ... }``, after ``!``, and after
    ``_rewrite_compound_background`` turns ``A && B &`` into ``A && { B & }``
    — a first-word-only skip that stops at ``{`` or ``echo`` is not enough.
    An unquoted or double-quoted ``$(...)`` or backtick is rewritten the same
    way, because an assignment outside the substitution does not reach the
    command inside it.
    """
    if not command or _depth > 8:
        return command
    command = _rewrite_substitutions(command, _depth)
    spans = _split_segments(command)
    pieces: list[str] = []
    changed = False
    for start, end in spans:
        segment = command[start:end]
        if (
            tool_needs_guard(segment)
            and _segment_has_slash_flag(segment)
            and not _already_guarded(segment)
        ):
            pieces.append(_guarded(segment))
            changed = True
        else:
            pieces.append(segment)
    if not changed:
        return command
    out: list[str] = []
    last = 0
    for (start, end), piece in zip(spans, pieces):
        out.append(command[last:start])
        out.append(piece)
        last = end
    out.append(command[last:])
    return "".join(out)
