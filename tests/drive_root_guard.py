"""Fail a Windows test run that creates a new top-level folder on a fixed drive.

A POSIX absolute path is drive-relative on Windows: ``/nope/x`` is ``\\nope\\x``
on the current drive. A test that meant the path to be fake creates a real
folder. Snapshot each fixed drive's top-level directories and name the test
that added one.
"""
from __future__ import annotations

import os
import sys
from typing import Mapping

DRIVE_FIXED = 3

# Session snapshot, set once. None until the session starts.
_session_snapshot: dict[str, frozenset[str]] | None = None
# nodeid -> new folders that test left behind.
_blamed: dict[str, tuple[str, ...]] = {}


def fixed_drive_roots() -> list[str]:
    """Drive roots Windows reports as fixed. Empty off Windows."""
    if sys.platform != "win32":
        return []
    import ctypes
    import string

    kernel = ctypes.windll.kernel32
    roots = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if kernel.GetDriveTypeW(root) == DRIVE_FIXED:
            roots.append(root)
    return roots


def top_level_dirs(root: str) -> frozenset[str] | None:
    """Directory names directly under *root*. None if the root cannot be listed."""
    names: set[str] = set()
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        names.add(entry.name)
                except OSError:
                    continue
    except OSError:
        return None
    return frozenset(names)


def snapshot_fixed_drives() -> dict[str, frozenset[str]]:
    """Top-level directory names of every fixed drive that can be listed."""
    found: dict[str, frozenset[str]] = {}
    for root in fixed_drive_roots():
        names = top_level_dirs(root)
        if names is not None:
            found[root] = names
    return found


def new_top_level_dirs(
    before: Mapping[str, frozenset[str]],
    after: Mapping[str, frozenset[str]],
) -> tuple[str, ...]:
    """Absolute paths of directories present in *after* but not *before*.

    A drive that could not be listed on one side is skipped, so a transient
    access error is not reported as a new folder. A drive that appears only
    in *after* is skipped too: its existing folders are not this test's.
    """
    created: list[str] = []
    for root, names in after.items():
        earlier = before.get(root)
        if earlier is None:
            continue
        for name in sorted(names - earlier):
            created.append(root + name)
    return tuple(created)


def begin_session() -> dict[str, frozenset[str]]:
    global _session_snapshot
    _session_snapshot = snapshot_fixed_drives()
    _blamed.clear()
    return _session_snapshot


def session_snapshot() -> dict[str, frozenset[str]]:
    if _session_snapshot is None:
        return begin_session()
    return _session_snapshot


def blame(nodeid: str, created: tuple[str, ...]) -> None:
    if created:
        _blamed[nodeid] = created


def blamed() -> dict[str, tuple[str, ...]]:
    return dict(_blamed)


def unblamed_new_dirs(after: Mapping[str, frozenset[str]] | None = None) -> tuple[str, ...]:
    """New folders since session start that no test has been named for."""
    start = session_snapshot()
    current = snapshot_fixed_drives() if after is None else after
    created = new_top_level_dirs(start, current)
    named = {path for paths in _blamed.values() for path in paths}
    return tuple(path for path in created if path not in named)
