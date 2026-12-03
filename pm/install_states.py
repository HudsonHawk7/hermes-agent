"""Reclaim per-checkout dependency state: keep what was used recently, inside a disk budget.

After a successful install, a second path bounds ``installs/`` to the checkouts that are live (the
running gateway's checkout, a Jump slot) plus every other state used inside
``worktrees.install_state_keep_hours`` (default 24 h), trimmed oldest-used first to
``worktrees.install_state_max_gb`` (default 12 GB). A counted "keep the newest one" policy deleted
the environment of the bot that ran five minutes ago, so each run rebuilt a multi-GB environment;
one host also carried 402 orphans (80 GB) after a fortnight. A held lock or a live lease still
fails closed, and an undetected live install skips that bound so a clock alone cannot delete it.
Every removal logs the state, its size and why it went.

Dependency state lives under ``<home>/installs/<install_key>`` where the key hashes the
checkout path (:func:`pm.environments.install_key`). Every ``hermes -w`` worktree, review tree
or scratch clone that boots the agent therefore commits a full environment (venv, test venv,
PM runtime, ~200 MB each).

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
recreates ``inputs/`` and every launch stamps ``last-used`` (see
:func:`pm.environments.mark_install_state_used`, called from the lease path) and takes a generation
lease, so a checkout that still exists behind a mount boundary and is used at all keeps its state.
One unused for longer is rebuilt by ``hermes pm repair`` / the next activation.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import time
from dataclasses import dataclass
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
    """When ``state`` was last used: the ``last-used`` stamp a launch writes, else the newest
    mtime among what a sync (``inputs/`` is recreated, ``facts.json`` rewritten) or a launch
    (a generation's lease dir, under ``leases/`` or an earlier release's ``.leases``) moves.
    Not the state dir itself: a part-way removal moves it, and that must not restart the clock
    for the retry."""
    from pm.environments import LAST_USED_MARKER

    paths = [state / LAST_USED_MARKER, state / "inputs", state / "facts.json", *state.glob("leases/*/*")]
    for generations in (state / "environments", state / "pm-runtime" / "generations"):
        if generations.is_dir():
            paths += [generation / ".leases" for generation in generations.iterdir()]
    mtimes = [0.0]
    for path in paths:
        with contextlib.suppress(OSError):
            mtimes.append(path.lstat().st_mtime)
    return max(mtimes)


def _worktrees_setting(data_root: Path, key: str, default: int):
    """A ``worktrees`` setting, read from the config of the data root that owns ``installs/``.

    Every profile of that root shares the store, so the active profile's config must not decide
    for the others: a named profile without the key would apply the default to a state the root
    opted out of reclaiming."""
    from hermes_cli.config import cfg_get, load_config_readonly
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    token = set_hermes_home_override(data_root)
    try:
        return cfg_get(load_config_readonly(), "worktrees", key, default=default)
    finally:
        reset_hermes_home_override(token)


def _retention_seconds(data_root: Path) -> float | None:
    """How long a state whose checkout is missing but not provably deleted is left alone."""
    days = _worktrees_setting(data_root, "install_state_retention_days", 14)
    return days * 86400 if isinstance(days, (int, float)) and days > 0 else None


def _keep_seconds(data_root: Path) -> float:
    """The keep window: a non-live state used inside it is kept, however many there are."""
    hours = _worktrees_setting(data_root, "install_state_keep_hours", DEFAULT_KEEP_HOURS)
    if not isinstance(hours, (int, float)) or hours < 0:
        logger.warning(
            "worktrees.install_state_keep_hours=%r is not a number of hours; using %s",
            hours,
            DEFAULT_KEEP_HOURS,
        )
        hours = DEFAULT_KEEP_HOURS
    return float(hours) * 3600


def _max_bytes(data_root: Path) -> int:
    """The disk budget across kept non-live states; 0 turns it off."""
    gigabytes = _worktrees_setting(data_root, "install_state_max_gb", DEFAULT_MAX_GB)
    if not isinstance(gigabytes, (int, float)) or gigabytes < 0:
        logger.warning(
            "worktrees.install_state_max_gb=%r is not a size in GB; using %s",
            gigabytes,
            DEFAULT_MAX_GB,
        )
        gigabytes = DEFAULT_MAX_GB
    return int(float(gigabytes) * 1024**3)


def _state_bytes(state: Path) -> int:
    """Bytes a state occupies, never following a link or a junction out of it."""
    total = 0
    pending = [state]
    while pending:
        current = pending.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            path = Path(entry.path)
            try:
                if entry.is_dir(follow_symlinks=False):
                    if not is_junction(path):
                        pending.append(path)
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return total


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


DEFAULT_KEEP_HOURS = 24
DEFAULT_MAX_GB = 12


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


@dataclass(frozen=True)
class RetentionPlan:
    """One retention pass, decided once: what stays, what goes, and why it went."""

    kept: set[str]
    evicted: dict[str, str]  # name -> "age" | "limit" | "count"
    sizes: dict[str, int]  # measured bytes for the states the budget looked at
    window_hours: float | None = None
    budget_bytes: int = 0


def plan_install_state_retention(
    installs: Path,
    *,
    keep_newest: int | None = None,
    keep_hours: float | None = None,
    max_bytes: int | None = None,
    live_names: set[str] | None = None,
    now: float | None = None,
) -> RetentionPlan:
    """Decide which state dirs stay.

    Live installs and Jump slots always stay. Every other state used inside *keep_hours* stays,
    then the oldest-used go until what stays fits *max_bytes*. ``keep_newest`` is the explicit
    count override (the old policy, kept for pinning exact retention in tests): when given, the
    window and the budget are not consulted.

    When *live_names* is empty, keep every non-orphan dir: a keep clock alone must not delete a
    live install detection missed.
    """
    if not installs.is_dir():
        return RetentionPlan(set(), {}, {})
    dirs = [p for p in installs.iterdir() if p.is_dir()]
    if live_names is None:
        live_names = live_install_state_names(installs)
    if not live_names:
        return RetentionPlan({p.name for p in dirs}, {}, {})
    others = [p for p in dirs if p.name not in live_names]
    kept = set(live_names)
    evicted: dict[str, str] = {}
    sizes: dict[str, int] = {}
    if keep_newest is not None:
        others.sort(key=_state_mtime, reverse=True)
        kept.update(p.name for p in others[: max(0, keep_newest)])
        evicted.update({p.name: "count" for p in others[max(0, keep_newest):]})
    else:
        now = time.time() if now is None else now
        data_root = installs.resolve().parent
        seconds = float(keep_hours) * 3600 if keep_hours is not None else _keep_seconds(data_root)
        budget = int(max_bytes) if max_bytes is not None else _max_bytes(data_root)
        used: list[tuple[float, Path]] = []
        for state in others:
            last = _last_used(state)
            if seconds > 0 and now - last <= seconds:
                used.append((last, state))
            else:
                evicted[state.name] = "age"
        if budget > 0:
            for _last, state in used:
                sizes[state.name] = _state_bytes(state)
            total = sum(sizes.values())
            for _last, state in sorted(used, key=lambda item: (item[0], item[1].name)):
                if total <= budget:
                    break
                evicted[state.name] = "limit"
                total -= sizes[state.name]
            used = [item for item in used if item[1].name not in evicted]
        kept.update(state.name for _last, state in used)
        kept = _with_junction_targets(installs, kept, evicted)
        return RetentionPlan(
            kept,
            {name: why for name, why in evicted.items() if name not in kept},
            sizes,
            window_hours=seconds / 3600,
            budget_bytes=budget,
        )
    kept = _with_junction_targets(installs, kept, evicted)
    return RetentionPlan(kept, evicted, sizes)


def _with_junction_targets(installs: Path, kept: set[str], evicted: dict[str, str]) -> set[str]:
    """A kept junction keeps the state dir behind it; a target is never evicted by name."""
    for name in list(kept):
        target_name = _junction_target_name(installs / name)
        if target_name is not None:
            kept.add(target_name)
            evicted.pop(target_name, None)
    return kept


def retain_install_state_names(
    installs: Path,
    *,
    keep_newest: int | None = None,
    keep_hours: float | None = None,
    max_bytes: int | None = None,
    live_names: set[str] | None = None,
    now: float | None = None,
) -> set[str]:
    """Names to keep: every live install, plus every state used inside the keep window, trimmed
    oldest-used first to the disk budget. See :func:`plan_install_state_retention`."""
    return plan_install_state_retention(
        installs,
        keep_newest=keep_newest,
        keep_hours=keep_hours,
        max_bytes=max_bytes,
        live_names=live_names,
        now=now,
    ).kept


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
    keep_newest: int | None = None,
    keep_hours: float | None = None,
    max_bytes: int | None = None,
    now: float | None = None,
) -> list[Path]:
    """Reclaim orphans, then drop unheld state dirs outside live + recently used + budget.

    Never deletes a held or leased dir. Never runs retention when live cannot be
    detected. A worktree rebuilds its state on next use, so the point is to not
    make it do that for an environment it used minutes ago.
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
    now = time.time() if now is None else now
    plan = plan_install_state_retention(
        installs,
        keep_newest=keep_newest,
        keep_hours=keep_hours,
        max_bytes=max_bytes,
        live_names=live,
        now=now,
    )
    for state in sorted(installs.iterdir(), key=lambda path: path.name):
        if state.name in plan.kept:
            continue
        if state.name not in plan.evicted:
            logger.debug("install state %s appeared during retention; left alone", state.name)
            continue
        if is_junction(state) or state.is_symlink():
            # Never empty a state dir through the link: remove the entry, leave the target whole.
            if _remove_link(state):
                removed.append(state)
                logger.info("removed non-retained install-state link %s", state.name)
            continue
        if not state.is_dir():
            continue
        size = plan.sizes.get(state.name) or _state_bytes(state)
        why = _eviction_note(plan, state, now)
        if _remove_unheld(state):
            removed.append(state)
            logger.info("install state %s removed: %.1f MB, %s", state.name, size / 1_000_000, why)
    return removed


def _eviction_note(plan: RetentionPlan, state: Path, now: float) -> str:
    """Why a state went, in words a person reading the log can act on."""
    reason = plan.evicted.get(state.name, "count")
    if reason == "limit":
        return f"over the {plan.budget_bytes / 1024**3:.1f} GB kept-state limit, oldest used first"
    if reason == "count":
        return "outside the explicit newest-N keep set"
    unused_hours = (now - _last_used(state)) / 3600
    return f"unused for {unused_hours:.1f} h, past the {plan.window_hours or 0:.0f} h keep window"


def reclaim_install_states(installs: Path | None = None) -> list[Path]:
    """Orphan reclaim plus live + recently-used retention inside the disk budget.

    Startup passes call the orphan path only: rebuilding a kept environment is the point, deleting
    one that another bot used minutes ago is what this replaces."""
    if installs is None:
        from pm.environments import installs_root

        installs = installs_root()
    return prune_install_states(installs)
