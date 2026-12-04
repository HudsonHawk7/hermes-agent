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

Attribution is deliberately cautious. A change proves only that the file changed while
that test was running: on a shared dev box another Hermes profile's boot can rewrite its
own config at the same moment, and no test was involved. So the report says what it knows,
prints the size and mtime on both sides of the change, and points at the profile's log
before laying the write on the test. A box that genuinely has another Hermes process
rewriting live configs under test can set :data:`HATCH_ENV` to downgrade the failure to a
loud warning; the default stays red.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Mapping

from tests.home_io_guard import suspended

#: Explicit opt-out for a shared dev box, named after the behaviour it relaxes. Set to a
#: truthy value (``1``) and a live-config change becomes a loud warning instead of a
#: failure. Never set in CI: a change there is always a test writing outside its home.
HATCH_ENV = "HERMES_TEST_ALLOW_LIVE_CONFIG_REWRITES"

#: Values that mean "off", so an exported ``=0`` cannot silently disable the guard.
_OFF = ("", "0", "false", "no", "off")


@dataclass(frozen=True)
class Fingerprint:
    """What one config file looked like when a snapshot was taken.

    ``digest`` alone decides whether the file changed; ``size`` and ``mtime_ns`` are carried
    so the failure report can show both sides of the change -- a 200-byte profile config
    rewritten to a 17-byte ``model: test-model`` looks nothing like a boot rewrite.
    """

    digest: str
    size: int
    mtime_ns: int


#: ``normcase(path)`` -> Fingerprint, taken once per pytest process.
_SESSION: dict[str, Fingerprint | None] | None = None
#: ``normcase(path)`` -> nodeids already failed for that path.
_BLAMED: dict[str, list[str]] = {}
#: ``normcase(path)`` -> the path as found, so a report shows the real spelling.
#: ``normcase`` lowercases on Windows; a failure that prints a mangled path is hard to act on.
_PATHS: dict[str, str] = {}


def _key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def escape_hatch_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """Whether this run downgrades a live-config change to a warning.

    Read at check time, not import time, so a nested run can be told by its parent.
    """
    value = (os.environ if environ is None else environ).get(HATCH_ENV, "")
    return value.strip().lower() not in _OFF


def live_config_paths(roots: Iterable[Path | str]) -> list[Path]:
    """The root config plus every profile's config under each real Hermes root."""
    found: dict[str, Path] = {}
    with suspended():
        for root in roots:
            root = Path(root)
            candidates = [root / "config.yaml", *(root / "profiles").glob("*/config.yaml")]
            for path in candidates:
                key = _key(path)
                found.setdefault(key, path)
                _PATHS.setdefault(key, str(path))
    return [found[key] for key in sorted(found)]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path: Path) -> Fingerprint | None:
    """The file's content hash plus its size and mtime, or ``None`` when it is not there.

    Content decides, not mtime: a touch, or a rewrite that produces the same bytes,
    changed nothing a test could have damaged, and failing on it would teach everyone to
    ignore the guard. A file that disappeared is a change worth failing.
    """
    with suspended():
        try:
            stat = path.stat()
            digest = _sha256(path)
        except OSError:  # absent, unreadable, or a broken link
            return None
    return Fingerprint(digest=digest, size=stat.st_size, mtime_ns=stat.st_mtime_ns)


def snapshot(roots: Iterable[Path | str]) -> dict[str, Fingerprint | None]:
    with suspended():
        return {_key(path): fingerprint(path) for path in live_config_paths(roots)}


def _digest(value: Fingerprint | None) -> str | None:
    return None if value is None else value.digest


def changed_paths(
    before: Mapping[str, Fingerprint | None], after: Mapping[str, Fingerprint | None]
) -> tuple[str, ...]:
    """Paths whose CONTENT was rewritten, created or deleted between two snapshots.

    Size and mtime ride along in a fingerprint but never make something a change on their
    own: a touch is not a rewrite.
    """
    return tuple(
        sorted(key for key in set(before) | set(after) if _digest(before.get(key)) != _digest(after.get(key)))
    )


def begin_session(roots: Iterable[Path | str]) -> dict[str, Fingerprint | None]:
    """Snapshot before the first test runs; a later comparison has no other baseline."""
    global _SESSION
    _SESSION = snapshot(roots)
    _BLAMED.clear()
    return _SESSION


def session_snapshot(roots: Iterable[Path | str]) -> dict[str, Fingerprint | None]:
    return _SESSION if _SESSION is not None else begin_session(roots)


def blame(nodeid: str, changed: Iterable[str]) -> None:
    """Record which test changed which config, so the session end does not re-report it."""
    for key in changed:
        _BLAMED.setdefault(key, []).append(nodeid)


def unblamed_changes(
    roots: Iterable[Path | str], before: dict[str, Fingerprint | None] | None = None
) -> tuple[str, ...]:
    """Config files that changed since ``before`` (default: session start) with no test named."""
    baseline = session_snapshot(roots) if before is None else before
    return tuple(key for key in changed_paths(baseline, snapshot(roots)) if key not in _BLAMED)


def _stamp(value: Fingerprint | None) -> str:
    """One side of a change: its size and mtime, or ``absent``."""
    if value is None:
        return "absent"
    when = datetime.fromtimestamp(value.mtime_ns / 1e9).astimezone()
    return f"{value.size} B, mtime {when.strftime('%Y-%m-%d %H:%M:%S %z')}"


def describe_change(
    key: str,
    before: Mapping[str, Fingerprint | None],
    after: Mapping[str, Fingerprint | None],
) -> str:
    """The file plus both sides of the change, so a reader can judge what happened."""
    return (
        f"  {_PATHS.get(key, key)}\n"
        f"      before: {_stamp(before.get(key))}\n"
        f"      after:  {_stamp(after.get(key))}\n"
    )


def _details(
    changed: Iterable[str],
    before: Mapping[str, Fingerprint | None] | None,
    after: Mapping[str, Fingerprint | None] | None,
) -> str:
    changed = tuple(changed)
    if before is None or after is None:
        return "".join(f"  {_PATHS.get(key, key)}\n" for key in changed)
    return "".join(describe_change(key, before, after) for key in changed)


def _attribution() -> str:
    return (
        "This is a real Hermes config on this machine, not a temporary one, and all that is\n"
        "proven is that it changed while that test was running: the test may have written it,\n"
        "or another Hermes process on this machine may have rewritten its own config at that\n"
        "moment (a profile's boot and its home maintenance do exactly that on a shared dev\n"
        "box). Match the after mtime against that profile's own log before laying the write\n"
        "on the test. A test that clobbers a config writes a small file under HERMES_HOME\n"
        "(tmp_path); the real one carries the operator's model, deny rules and trusted\n"
        f"identities. On a shared box only, setting {HATCH_ENV}=1 downgrades this to a warning\n"
        "and the run is NOT failing; the default, and CI, stay red.\n"
    )


def failure_message(
    nodeid: str,
    changed: Iterable[str],
    before: Mapping[str, Fingerprint | None] | None = None,
    after: Mapping[str, Fingerprint | None] | None = None,
) -> str:
    return (
        f"a live Hermes config.yaml changed during {nodeid}:\n"
        + _details(changed, before, after)
        + _attribution()
    )


def warning_message(
    nodeid: str,
    changed: Iterable[str],
    before: Mapping[str, Fingerprint | None] | None = None,
    after: Mapping[str, Fingerprint | None] | None = None,
) -> str:
    """The escape hatch's output: the same facts, said loudly, and the run is not proof."""
    return (
        f"live-config guard OVERRIDDEN by {HATCH_ENV}: a live Hermes config.yaml changed\n"
        f"during {nodeid} and this run is NOT failing:\n"
        + _details(changed, before, after)
        + "This run does not prove that live configs were left alone.\n"
    )
