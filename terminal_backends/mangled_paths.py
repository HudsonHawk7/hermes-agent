"""Detect folders a POSIX path created on the wrong drive.

When a native program receives ``/s/ForceAgents/x`` untouched, Windows resolves
it relative to the drive it started on, so a command meant for ``S:`` can leave
``C:\\s`` (and ``/c/...`` leaves ``S:\\c``, ``/tmp`` leaves ``S:\\tmp``). Those
folders are small and easy to miss until they hold gigabytes.

This module names them instead of letting them accumulate silently. Snapshot
the fixed drives' top level before a terminal command and scan again after it,
so the warning names the command that created the folder, not the one that
followed. It reads directory names only, never contents, and never deletes.
"""

from __future__ import annotations

import logging
import os
import string
import threading

# Folders a mangled POSIX path leaves at a drive root.
_POSIX_ROOTS = frozenset(
    {"tmp", "dev", "srv", "usr", "home", "etc", "var", "mnt", "proc", "sys", "nope", "fake"}
)


def is_suspicious_root_name(name: str) -> bool:
    """True when a top-level folder name looks like a swallowed POSIX path.

    Single letters (``c``, ``s``, ``d``) are drive letters, and the short
    POSIX roots (``tmp``, ``dev``, ``srv`` ...) are what ``/tmp``-style paths
    turn into when Windows reads them relative to a drive.
    """
    lowered = name.strip().lower()
    if not lowered:
        return False
    if len(lowered) == 1 and lowered in string.ascii_lowercase:
        return True
    return lowered in _POSIX_ROOTS


def fixed_drive_roots() -> list[str]:
    """Root paths of the local fixed drives (``C:\\``, ``S:\\`` ...).

    Returns an empty list off Windows. Network and removable drives are left
    out: a mangled path only lands on a drive the command actually ran from.
    """
    if os.name != "nt":
        return []
    try:
        import ctypes

        mask = ctypes.windll.kernel32.GetLogicalDrives()
        roots: list[str] = []
        for i, letter in enumerate(string.ascii_uppercase):
            if not mask & (1 << i):
                continue
            root = f"{letter}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
                roots.append(root)
        return roots
    except Exception:
        # Detection must never break a terminal call.
        return []


def list_mangled_roots(roots: list[str]) -> set[str]:
    """Every suspicious top-level folder directly under one of ``roots``."""
    found: set[str] = set()
    for root in roots:
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False) and is_suspicious_root_name(entry.name):
                            found.add(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def find_new_mangled_roots(roots: list[str], baseline: set[str]) -> list[str]:
    """Suspicious folders that were not in ``baseline``, sorted for a stable report."""
    return sorted(list_mangled_roots(roots) - set(baseline))


# --- Terminal integration ---------------------------------------------------

_LOGGER = logging.getLogger("hermes.terminal.mangled_paths")
_REPORTED: set[str] = set()
_LOCK = threading.Lock()


def reset_for_tests() -> None:
    """Clear the once-per-folder set so a test starts from a clean report."""
    with _LOCK:
        _REPORTED.clear()


def snapshot_mangled_roots(roots: list[str] | None = None) -> set[str]:
    """Suspicious drive-root folders present right now. Call this before the command."""
    if os.name != "nt":
        return set()
    try:
        return list_mangled_roots(roots if roots is not None else fixed_drive_roots())
    except Exception:
        return set()


def report_new_mangled_roots(
    command: str, before: set[str], roots: list[str] | None = None,
) -> list[str]:
    """Folders that appeared since ``before``. The warning names ``command``.

    Call this after the command that ``before`` was snapped for. A folder is
    reported once. Never raises, never deletes.
    """
    if os.name != "nt":
        return []
    try:
        found_roots = roots if roots is not None else fixed_drive_roots()
        new = find_new_mangled_roots(found_roots, before)
    except Exception:
        return []
    with _LOCK:
        fresh = [path for path in new if path not in _REPORTED]
        _REPORTED.update(fresh)
    if not fresh:
        return []
    shown = command.strip().replace("\n", " ")
    if len(shown) > 300:
        shown = shown[:300]
    _LOGGER.warning(
        "mangled path folders appeared on a drive root after this terminal command: %s; "
        "command: %s. A native program read a POSIX path (/s/..., /c/..., /tmp) relative to "
        "the current drive. Pass drive paths (S:/..., C:/...) or `cygpath -m` paths to native "
        "tools, not MSYS paths.",
        ", ".join(fresh),
        shown,
    )
    return fresh
