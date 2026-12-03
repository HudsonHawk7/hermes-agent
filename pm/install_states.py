"""Reclaim per-checkout dependency state whose checkout is gone.

After a successful install, a second path bounds ``installs/`` to the checkout the running gateway uses plus the newest other state dir. Worktrees rebuild on next use. A held lock or a live lease still fails closed, and an undetected live install skips that bound so mtime alone cannot delete it.

Dependency state lives under ``<home>/installs/<install_key>`` where the key hashes the
checkout path (:func:`pm.environments.install_key`). Every ``hermes -w`` worktree, review tree
or scratch clone that boots the agent therefore commits a full environment (venv, test venv,
PM runtime, ~200 MB each), and nothing removed it when the tree was deleted: one developer
host carried 402 such orphans (80 GB) after a fortnight of worktree campaigns.

The state dir records the checkout it belongs to in ``inputs/.project-root`` (written by
:func:`pm.environments.record_activation_inputs`). A missing path alone does not prove the
checkout is gone: a data root shared with a container (``-v ~/.hermes:/opt/data``) or an
unmounted volume records paths this process cannot see. So a dir is an orphan only when its
checkout sat where this process can see that it was deleted -- under the data root that owns
``installs/`` (scratch clones, the runtime checkout) or directly in a ``.worktrees/`` dir that
still exists. Removal still fails closed on anything a live process could hold: the install
lock, or a dependency / PM runtime generation lease.

A checkout elsewhere (``~/.cache/review-1/head``, a scratch clone outside the data root) can never
be proved deleted, so its missing checkout alone would keep the state forever. It is reclaimed
once the state has also gone unused for ``worktrees.install_state_retention_days``: every sync
recreates ``inputs/`` and every launch takes a generation lease (moving its
dir under ``leases/``), so a checkout that still exists behind a mount boundary and is used at all
keeps its state. One unused for longer is rebuilt by ``hermes pm repair`` / the next activation.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import time
from pathlib import Path

from pm.filesystem import is_junction, long_root

logger = logging.getLogger(__name__)


def _junction_target_name(entry: Path) -> str | None:
    """The real state dir behind an ``installs/`` entry that is a link, by name.

    A junction is how a state dir is moved to another disk without losing its path, and
    ``Path.is_symlink()`` is False for one. Its target is a deletion candidate in its own right
    whenever it is reachable under a second name, so a kept entry keeps its target too.
    """
    if not (entry.is_symlink() or is_junction(entry)):
        return None
    try:
        target = entry.resolve()
    except OSError:
        return None
    return target.name if target.is_dir() and target.name else None


def _remove_link(entry: Path) -> bool:
    """Remove one ``installs/`` entry that is a link: the entry, never what it points at.

    A junction is removed by ``rmdir`` (the target stays); a symlink is unlinked. Recursing with
    ``rmtree`` instead would walk through the link and empty the real state dir behind it.
    """
    with contextlib.suppress(OSError):
        if is_junction(entry) or (os.name == "nt" and entry.is_dir()):
            entry.rmdir()
        else:
            entry.unlink()
    return not os.path.lexists(entry)


def _slot_checkouts(data_root: Path) -> list[Path]:
    """Every jump slot that is a real checkout under ``<data root>/slots``."""
    from hermes_cli.jump import Layout

    layout = Layout(data_root)  # derived from installs/, never a hardcoded home
    return [path for path in (layout.slot_path(slot) for slot in ("A", "B")) if (path / "hermes_cli").is_dir()]


def _slot_state_names(installs: Path, slots: list[Path]) -> set[str]:
    """State dirs that hold a slot's environment under a name its path no longer hashes to.

    ``jump adopt`` turns the live ``hermes-agent`` checkout into ``slots/A``, and a state dir keeps
    the key of the path it was first built under. The slot's own key alone would leave that state
    unkept -- slot A lost its environment this way -- so a state whose record names a slot checkout
    is kept by its own name as well.
    """
    if not slots:
        return set()
    wanted = {slot.resolve() for slot in slots}
    names: set[str] = set()
    for entry in installs.iterdir():
        record = entry / "inputs" / ".project-root"
        if not record.is_file():
            continue
        try:
            root = Path(record.read_text(encoding="utf-8-sig").strip()).resolve()
        except OSError:
            continue
        if root in wanted:
            names.add(entry.name)
    return names


def _provably_deleted(root: Path, data_root: Path) -> bool:
    if root.exists():
        return False
    return root.is_relative_to(data_root) or (root.parent.name == ".worktrees" and root.parent.is_dir())


def _last_used(state: Path) -> float:
    """Newest mtime among what a sync (``inputs/`` is recreated, ``facts.json`` rewritten) or a
    launch (a generation's lease dir, under ``leases/`` or an earlier release's ``.leases``)
    moves. Not the state dir itself: a part-way removal moves it, and that must not restart the
    clock for the retry."""
    paths = [state / "inputs", state / "facts.json", *state.glob("leases/*/*")]
    for generations in (state / "environments", state / "pm-runtime" / "generations"):
        if generations.is_dir():
            paths += [generation / ".leases" for generation in generations.iterdir()]
    mtimes = [0.0]
    for path in paths:
        with contextlib.suppress(OSError):
            mtimes.append(path.lstat().st_mtime)
    return max(mtimes)


def _retention_seconds(data_root: Path) -> float | None:
    """The store-wide retention, from the config of the data root that owns ``installs/``.
    Every profile of that root shares the store, so the active profile's config must not decide
    for the others: a named profile without the key would apply the default to a state the root
    opted out of reclaiming."""
    from hermes_cli.config import cfg_get, load_config_readonly
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    token = set_hermes_home_override(data_root)
    try:
        days = cfg_get(load_config_readonly(), "worktrees", "install_state_retention_days", default=14)
    finally:
        reset_hermes_home_override(token)
    return days * 86400 if isinstance(days, (int, float)) and days > 0 else None


def _is_orphan(state: Path, data_root: Path, retention: float | None) -> bool:
    record = state / "inputs" / ".project-root"
    if not state.is_dir() or not record.is_file():
        return False
    try:
        root = record.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return False
    if not root or Path(root).exists():
        return False
    return _provably_deleted(Path(root), data_root) or (
        retention is not None and time.time() - _last_used(state) > retention)


def orphan_install_states(installs: Path) -> list[Path]:
    """State dirs whose recorded checkout is provably deleted, or missing and unused past the
    retention period. Dirs without a record, and dirs whose checkout exists, are left alone."""
    if not installs.is_dir():
        return []
    data_root = installs.resolve().parent
    retention = _retention_seconds(installs.parent)
    return [state for state in sorted(installs.iterdir()) if _is_orphan(state, data_root, retention)]


@contextlib.contextmanager
def _install_lock(state: Path):
    """Hold the state's install lock (``runtime_lock``'s) without waiting: yields False while
    another process holds it, or when it cannot even be opened."""
    from hermes_cli.runtime_state import install_lock_paths
    from pm.filesystem import moved_lock

    with contextlib.ExitStack() as stack:
        try:
            held = stack.enter_context(moved_lock(*install_lock_paths(state), timeout=0))
        except OSError:
            held = False
        yield held


def _leased(state: Path) -> bool:
    """True while a generation lease (dependency env or PM runtime) is held."""
    from hermes_cli.runtime_state import leases_held

    for generations in (state / "environments", state / "pm-runtime" / "generations"):
        if generations.is_dir():
            for generation in generations.iterdir():
                if generation.is_dir() and leases_held(generation):
                    return True
    return False


_KEPT_UNTIL_LAST = frozenset({"inputs", ".install.lock", "locks"})


def _unlink_locks(state: Path) -> None:
    for lock in (state / ".install.lock", *(state / "locks").glob("*")):
        with contextlib.suppress(OSError):
            lock.unlink()
    with contextlib.suppress(OSError):
        (state / "locks").rmdir()


def _remove_contents(state: Path) -> bool:
    """Remove everything but the record and the held lock; True when nothing else is left.
    The record goes last, and only once everything else is gone: the startup prune runs on a
    daemon thread and a removal can fail part-way (an open file on Windows, a read-only dir), and
    a dir that lost its record first would never be recognised again."""
    for child in state.iterdir():
        if child.name in _KEPT_UNTIL_LAST:
            continue
        if is_junction(child):
            _remove_link(child)  # a child junction is unlinked, never emptied through
        elif child.is_dir() and not child.is_symlink():
            shutil.rmtree(long_root(child), ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                child.unlink()
    return not any(child.name not in _KEPT_UNTIL_LAST for child in state.iterdir())


def collect_orphan_install_states(installs: Path) -> list[Path]:
    """Remove every unheld orphan state dir under *installs*; returns what was removed.

    Each candidate is re-checked under its install lock right before removal: removing a large
    orphan takes long enough for another state to be synced or launched (lease taken and
    released) since the candidates were listed, and that use must keep it."""
    if not installs.is_dir():
        return []
    data_root = installs.resolve().parent
    retention = _retention_seconds(installs.parent)
    removed: list[Path] = []
    for state in [s for s in sorted(installs.iterdir()) if _is_orphan(s, data_root, retention)]:
        if is_junction(state) or state.is_symlink():
            # The record was read through the link: remove the entry, never what it points at.
            if _remove_link(state):
                removed.append(state)
                logger.info("removed orphan install-state link %s", state.name)
            continue
        with _install_lock(state) as locked:
            if not locked or not _is_orphan(state, data_root, retention) or _leased(state):
                logger.debug("orphan install state %s is held or back in use; skipped", state.name)
                continue
            emptied = _remove_contents(state)
            if emptied:  # still under the lock: only the record is left, so it goes last
                shutil.rmtree(long_root(state / "inputs"), ignore_errors=True)
                # POSIX: unlink while still holding it. A launcher already waiting on this file
                # then sees it gone once it gets the lock and retries on a fresh one (lock_path);
                # unlinked after release, the path could be a file that launcher just made.
                if os.name != "nt":
                    _unlink_locks(state)
        if not emptied:
            logger.debug("orphan install state %s only partly removed; retried next pass", state.name)
            continue
        # Non-recursive: a launch from a checkout recreated at the same path may have taken the
        # lock the moment it was released and written here; its files make rmdir fail, not vanish.
        if os.name == "nt":  # an open file cannot be unlinked: a waiting launcher keeps it
            _unlink_locks(state)
        with contextlib.suppress(OSError):
            state.rmdir()
        if not state.exists():
            removed.append(state)
    return removed


DEFAULT_KEEP_NEWEST = 1


def _checkout_root_from_entry(entry: Path) -> Path | None:
    """Walk up from a launcher or module path to the checkout that contains ``hermes_cli``.

    The published launcher records ``argv[0]`` as ``…/hermes_cli/main.py`` (see
    ``gateway.status._record_argv``), so the immediate parent is the package dir, not the
    checkout root. Taking only ``.parent`` would look for ``hermes_cli/hermes_cli`` and miss.
    """
    try:
        path = entry.resolve()
    except OSError:
        return None
    start = path if path.is_dir() else path.parent
    for candidate in (start, *start.parents):
        if (candidate / "hermes_cli").is_dir():
            return candidate
    return None


def live_install_state_names(installs: Path) -> set[str]:
    """State-dir names the running gateway's checkout still needs.

    Reads the gateway lock when one is held, plus the install next to this
    ``installs/`` tree (the live checkout), plus every jump slot checkout under
    ``<data root>/slots``: each slot is a full install, and the standby slot's environment
    must survive or ``hermes jump back`` finds the slot not ready. A kept entry that is a
    junction also keeps the state dir behind it, by name.
    Empty means detection failed.
    Callers must not mtime-prune on an empty set.
    """
    from pm.environments import install_key

    names: set[str] = set()
    data_root = installs.resolve().parent
    lock = data_root / "gateway.lock"
    if lock.is_file():
        # Stale lock files still on disk must not shape retention; only a held flock counts.
        from gateway.status import is_gateway_runtime_lock_active

        try:
            held = is_gateway_runtime_lock_active(lock)
        except OSError:
            held = True  # unknown ownership: keep argv rather than drop a live checkout
        if held:
            try:
                payload = json.loads(lock.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = None
            argv = payload.get("argv") if isinstance(payload, dict) else None
            if isinstance(argv, list) and argv and argv[0]:
                root = _checkout_root_from_entry(Path(str(argv[0])))
                if root is not None:
                    names.add(install_key(root))
    sibling = data_root / "hermes-agent"
    if (sibling / "hermes_cli").is_dir():
        names.add(install_key(sibling))
    slots = _slot_checkouts(data_root)
    names.update(install_key(slot) for slot in slots)
    names.update(_slot_state_names(installs, slots))
    for name in list(names):
        target_name = _junction_target_name(installs / name)
        if target_name is not None:
            names.add(target_name)
    return names


def _state_mtime(state: Path) -> float:
    try:
        return state.stat().st_mtime
    except OSError:
        return 0.0


def retain_install_state_names(
    installs: Path,
    *,
    keep_newest: int = DEFAULT_KEEP_NEWEST,
    live_names: set[str] | None = None,
) -> set[str]:
    """Names to keep: every detected live install, plus the newest *keep_newest* others.

    When *live_names* is empty, keep every non-orphan dir. Mtime keep-newest
    alone must not delete a live install detection missed.
    """
    if not installs.is_dir():
        return set()
    dirs = [p for p in installs.iterdir() if p.is_dir()]
    if live_names is None:
        live_names = live_install_state_names(installs)
    if not live_names:
        return {p.name for p in dirs}
    others = [p for p in dirs if p.name not in live_names]
    others.sort(key=_state_mtime, reverse=True)
    kept = set(live_names)
    kept.update(p.name for p in others[: max(0, keep_newest)])
    for name in list(kept):  # a kept junction keeps the state dir behind it too
        target_name = _junction_target_name(installs / name)
        if target_name is not None:
            kept.add(target_name)
    return kept


def _remove_unheld(state: Path) -> bool:
    """Remove one state dir with carry's lock protocol. False when held or partial."""
    emptied = False
    with _install_lock(state) as locked:
        if not locked or _leased(state):
            logger.debug("install state %s is held or leased; retention skipped", state.name)
            return False
        emptied = _remove_contents(state)
        if emptied:
            shutil.rmtree(state / "inputs", ignore_errors=True)
            if os.name != "nt":
                _unlink_locks(state)
    if not emptied:
        logger.debug("install state %s only partly removed; retried next pass", state.name)
        return False
    if os.name == "nt":
        _unlink_locks(state)
    with contextlib.suppress(OSError):
        state.rmdir()
    return not state.exists()


def prune_install_states(
    installs: Path,
    *,
    keep_newest: int = DEFAULT_KEEP_NEWEST,
) -> list[Path]:
    """Reclaim orphans, then drop unheld state dirs outside live + newest.

    Never deletes a held or leased dir. Never runs mtime retention when live
    cannot be detected. A worktree rebuilds its state on next use.
    """
    removed = collect_orphan_install_states(installs)
    if not installs.is_dir():
        return removed
    live = live_install_state_names(installs)
    if not live:
        logger.warning(
            "install retention skipped: live install not detected under %s", installs
        )
        return removed
    keep = retain_install_state_names(installs, keep_newest=keep_newest, live_names=live)
    for state in sorted(installs.iterdir(), key=lambda path: path.name):
        if state.name in keep:
            continue
        if is_junction(state) or state.is_symlink():
            # Never empty a state dir through the link: remove the entry, leave the target whole.
            if _remove_link(state):
                removed.append(state)
                logger.info("removed non-retained install-state link %s", state.name)
            continue
        if not state.is_dir():
            continue
        if _remove_unheld(state):
            removed.append(state)
            logger.info("reclaimed non-retained install state %s", state.name)
    return removed


def reclaim_install_states(installs: Path | None = None) -> list[Path]:
    """Orphan reclaim plus live+newest retention. Startup passes call the orphan path only."""
    if installs is None:
        from pm.environments import installs_root

        installs = installs_root()
    return prune_install_states(installs)
