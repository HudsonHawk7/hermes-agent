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

# A shell command word position: start of text or after a control operator.
_COMMAND_START = "\\A\\s*(?:[{]\\s*!?\\s*)?|(?<=[;&|()])\\s*(?:[{]\\s*!?\\s*)?"
_QUOTE_CHARS = "'\""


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


def _first_word(segment: str) -> str | None:
    """The command word of a segment, or None for assignments-only text.

    Strips a leading environment assignment (``FOO=bar``) so
    ``MSYS_NO_PATHCONV=1 tasklist`` is still recognised as invoking tasklist.
    """
    text = segment.strip()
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
    base = word.replace("\\", "/").rsplit("/", 1)[-1]
    return base in SLASH_SWITCH_TOOLS


def _segment_has_slash_flag(segment: str) -> bool:
    """True when a segment carries a ``/X`` style switch outside quotes."""
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "", segment)
    return re.search(r"(^|\s)/(?:[A-Za-z?][\w:-]*)(?=\s|$|[;&|])", text) is not None


_GUARD = "MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=* "


def _guarded(segment: str) -> str:
    """Prefix one command segment with the per-command conversion opt-out."""
    stripped = segment.lstrip()
    lead = segment[: len(segment) - len(stripped)]
    return f"{lead}{_GUARD}{stripped}"


def guard_slash_switch_commands(command: str) -> str:
    """Prefix each slash-switch command line with its conversion opt-out.

    A plain command is returned unchanged, so its POSIX arguments still convert
    the way Git Bash means them to. A command that invokes ``tasklist /FO``,
    ``schtasks /Query`` or ``cmd /c`` is returned with the opt-out on that
    segment only, which is what keeps #56700 / #56147 fixed.
    """
    if not command or "MSYS_NO_PATHCONV=" in command:
        return command
    spans = _split_segments(command)
    pieces: list[str] = []
    changed = False
    for start, end in spans:
        segment = command[start:end]
        if tool_needs_guard(segment) and _segment_has_slash_flag(segment):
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
