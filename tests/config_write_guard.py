"""Fail a test run that rewrites a LIVE Hermes ``config.yaml``.

The home-I/O guard in :mod:`tests.home_io_guard` refuses Python I/O made *inside* the
test process. It cannot see a write made by a child process or a native library, and it
never runs at all when the file is executed without this directory's ``conftest.py`` --
and exactly that happened on 2026-11-29: a speaker-ID test resolved a live profile as
its home and replaced that profile's whole ``config.yaml`` (its model, its deny rules
and its trusted identities) with ``model: test-model``.

This is the backstop for the whole suite: snapshot the root ``config.yaml`` and every
``profiles/*/config.yaml`` under the real Hermes roots before the run, compare after
each test, and fail naming the test that changed one.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Iterable

from tests.home_io_guard import suspended

#: A config file's sha256; ``None`` when the file is absent.
Fingerprint = str | None

#: ``normcase(path)`` -> Fingerprint, taken once per pytest process.
_SESSION: dict[str, Fingerprint] | None = None
#: ``normcase(path)`` -> nodeids already failed for that path.
_BLAMED: dict[str, list[str]] = {}


def _key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def live_config_paths(roots: Iterable[Path | str]) -> list[Path]:
    """The root config plus every profile's config under each real Hermes root."""
    found: dict[str, Path] = {}
    with suspended():
        for root in roots:
            root = Path(root)
            candidates = [root / "config.yaml", *(root / "profiles").glob("*/config.yaml")]
            for path in candidates:
                found.setdefault(_key(path), path)
    return [found[key] for key in sorted(found)]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path: Path) -> Fingerprint:
    """The file's content hash, or ``None`` when it is not there to read.

    Content decides, not mtime: a touch, or a rewrite that produces the same bytes,
    changed nothing a test could have damaged, and failing on it would teach everyone to
    ignore the guard. A file that disappeared is a change worth failing.
    """
    try:
        return _sha256(path)
    except OSError:  # absent, unreadable, or a broken link
        return None


def snapshot(roots: Iterable[Path | str]) -> dict[str, Fingerprint]:
    with suspended():
        return {_key(path): fingerprint(path) for path in live_config_paths(roots)}


def changed_paths(
    before: dict[str, Fingerprint], after: dict[str, Fingerprint]
) -> tuple[str, ...]:
    """Paths that were rewritten, created or deleted between two snapshots."""
    return tuple(sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key)))


def begin_session(roots: Iterable[Path | str]) -> dict[str, Fingerprint]:
    """Snapshot before the first test runs; a later comparison has no other baseline."""
    global _SESSION
    _SESSION = snapshot(roots)
    _BLAMED.clear()
    return _SESSION


def session_snapshot(roots: Iterable[Path | str]) -> dict[str, Fingerprint]:
    return _SESSION if _SESSION is not None else begin_session(roots)


def blame(nodeid: str, changed: Iterable[str]) -> None:
    """Record which test changed which config, so the session end does not re-report it."""
    for key in changed:
        _BLAMED.setdefault(key, []).append(nodeid)


def unblamed_changes(
    roots: Iterable[Path | str], before: dict[str, Fingerprint] | None = None
) -> tuple[str, ...]:
    """Config files that changed since ``before`` (default: session start) with no test named."""
    baseline = session_snapshot(roots) if before is None else before
    return tuple(key for key in changed_paths(baseline, snapshot(roots)) if key not in _BLAMED)


def failure_message(nodeid: str, changed: Iterable[str]) -> str:
    return (
        "a live Hermes config.yaml was rewritten during "
        f"{nodeid}:\n"
        + "".join(f"  {path}\n" for path in changed)
        + "A test writes its own config.yaml under HERMES_HOME (tmp_path); the real one "
        "carries the operator's model, deny rules and trusted identities."
    )
