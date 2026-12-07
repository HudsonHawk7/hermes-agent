"""Task workspace lifecycle: scratch/dir/worktree resolution (incl. git worktree creation), post-completion cleanup with containment guards, worker tmux teardown and the first-use scratch-workspace tip.

Split out of ``hermes_cli.kanban_db``; origin-resident helpers are reached
late-bound via ``_kb`` (import-cycle breaking) so monkeypatching
``kanban_db.<name>`` keeps working.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import time
import unicodedata
from pathlib import Path
from typing import Optional
from typing import TYPE_CHECKING
import contextlib

from hermes_cli.worktree_ops import release_lsp_clients

if TYPE_CHECKING:
    from hermes_cli.kanban_db import Task

_REMOVABLE_KINDS = ("scratch", "worktree")


def _path_key(path: Path | str | None) -> str:
    """Unicode-form-insensitive identity for a filesystem path.

    macOS hands back DECOMPOSED path strings (NFD: ``o`` + U+0308) for names the
    user typed in composed form (NFC: ``ö``) — a OneDrive/FileProvider path like
    ``OneDrive-Persönlich`` round-trips through ``git rev-parse --show-toplevel``
    as NFD while the DB row holds NFC. Raw ``Path`` equality then reports a real
    repo root as "not a repo" purely on Unicode form, so every path identity
    check here goes through this key.
    """
    return unicodedata.normalize("NFC", str(path)) if path is not None else ""

# Statuses after which a task no longer needs a workspace: a child stops
# needing its parent's handoff artifacts, and a sharer stops holding a dir.
_TERMINAL_STATUSES_SQL = "('done', 'archived', 'failed', 'cancelled')"

_ACTIVE_CHILDREN_SQL = (
    "SELECT 1 FROM task_links l "
    "JOIN tasks t ON t.id = l.child_id "
    f"WHERE l.parent_id = ? AND t.status NOT IN {_TERMINAL_STATUSES_SQL} "
    "LIMIT 1"
)

_WORKSPACE_ROW_SQL = "SELECT workspace_kind, workspace_path, branch_name FROM tasks WHERE id = ?"


def _git(repo_root: Path, *args: str, timeout: int) -> subprocess.CompletedProcess:
    """``git -C repo_root args``; never raises on a non-zero exit.

    :func:`noninteractive_repo_git_env` (GHSA-7x36-8jrh-v4pw): the dispatcher runs ``worktree add``
    unattended, which executes the repo's hooks, ``core.fsmonitor`` and smudge filters.
    """
    from hermes_cli._subprocess_compat import FILTER_DISCOVERY_FAILED, noninteractive_repo_git_env
    env = noninteractive_repo_git_env(repo_root)
    if env is None:
        return subprocess.CompletedProcess(["git", "-C", str(repo_root), *args], 1, "", FILTER_DISCOVERY_FAILED)
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True, encoding='utf-8', errors='replace',
        timeout=timeout,
        check=False,
        stdin=subprocess.DEVNULL,
        env=env,
    )


def _has_active_children(conn: sqlite3.Connection, task_id: str) -> bool:
    return conn.execute(_ACTIVE_CHILDREN_SQL, (task_id,)).fetchone() is not None


_TERMINAL_TASK_SQL = (
    f"SELECT 1 FROM tasks WHERE id = ? AND status IN {_TERMINAL_STATUSES_SQL}"
)


def _is_terminal_task(conn: sqlite3.Connection, task_id: str) -> bool:
    return conn.execute(_TERMINAL_TASK_SQL, (task_id,)).fetchone() is not None


_OTHER_LIVE_PATHS_SQL = (
    "SELECT workspace_path FROM tasks "
    "WHERE id != ? AND workspace_path IS NOT NULL "
    f"AND status NOT IN {_TERMINAL_STATUSES_SQL}"
)
# Sibling boards mint their own ids, so the id being cleaned up here can
# name a different live task there. Do not exclude it.
_ANY_LIVE_PATHS_SQL = (
    "SELECT workspace_path FROM tasks "
    "WHERE workspace_path IS NOT NULL "
    f"AND status NOT IN {_TERMINAL_STATUSES_SQL}"
)


def _conn_uses_path(
    conn: sqlite3.Connection, task_id: str, key: str, *, exclude_task_id: bool = True
) -> bool:
    if exclude_task_id:
        rows = conn.execute(_OTHER_LIVE_PATHS_SQL, (task_id,)).fetchall()
    else:
        rows = conn.execute(_ANY_LIVE_PATHS_SQL).fetchall()
    for row in rows:
        other = row["workspace_path"]
        if not other:
            continue
        try:
            other_key = _path_key(Path(other).expanduser().resolve(strict=False))
        except OSError:
            continue
        if other_key == key:
            return True
    return False


def _sibling_board_db_files(conn: sqlite3.Connection) -> list[Path]:
    """Every other board's ``kanban.db``. Raises ``OSError`` when the set is unknown.

    ``kanban_db_path`` follows ``HERMES_KANBAN_DB`` and would collapse every
    slug onto the pinned file, so the scan uses the on-disk layout: the
    default board at ``<home>/kanban.db`` and named boards at
    ``<home>/kanban/boards/<slug>/kanban.db``.
    """
    from hermes_cli.kanban_db_connect import _main_db_file  # late: import cycle

    current_file = _main_db_file(conn)
    current = Path(current_file).resolve() if current_file else None
    candidates = [_kb.kanban_home() / "kanban.db"]
    root = _kb.boards_root()
    if root.is_dir():
        for child in root.iterdir():
            if child.is_dir():
                candidates.append(child / "kanban.db")
    found: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        if not path.is_file():
            continue
        resolved = path.resolve()
        if current is not None and resolved == current:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        found.append(resolved)
    return found


def _board_for_conn(conn: sqlite3.Connection) -> str:
    """Slug of the board whose database *conn* is, else the active board.

    The worktree sweep must judge ownership by the board it is reading rows
    from. ``hermes kanban --board X gc`` scopes the DB through a context
    override while ``kanban current`` (or ``HERMES_KANBAN_BOARD``) can name a
    different board in the same process, so neither the pointer nor the env
    pin is authoritative here — the open file is.
    """
    try:
        from hermes_cli.kanban_db_connect import _main_db_file  # late: import cycle

        name = _main_db_file(conn)
        if name:
            db_file = Path(name).resolve()
            home = _kb.kanban_home().resolve()
            if _path_key(db_file) == _path_key(home / "kanban.db"):
                return _kb.DEFAULT_BOARD
            if db_file.name == "kanban.db" and _path_key(db_file.parent.parent) == _path_key(
                home / "kanban" / "boards"
            ):
                return db_file.parent.name
    except (OSError, sqlite3.Error):
        pass
    try:
        return _kb.get_current_board() or _kb.DEFAULT_BOARD
    except Exception:
        return _kb.DEFAULT_BOARD


def _other_board_uses_path(db_file: Path, task_id: str, key: str) -> bool:
    uri = db_file.as_uri() + "?mode=ro"
    other = sqlite3.connect(uri, uri=True, timeout=1.0)
    try:
        other.row_factory = sqlite3.Row
        return _conn_uses_path(other, task_id, key, exclude_task_id=False)
    finally:
        other.close()


def _workspace_in_use_by_other(
    conn: sqlite3.Connection, task_id: str, path: Path | str
) -> Optional[str]:
    """Why *path* must be kept: ``"shared"``, ``"unknown"``, or None when free.

    ``gc``, completion and deferred parent cleanup used to ``rmtree`` a shared
    ``workspace_path`` as soon as one of its tasks went terminal. Compare the
    resolved path: a row may store ``~`` or a symlinked spelling.

    The connection covers one board. A ready task on a named board can point
    at the same directory. If that set of databases cannot be read, refuse
    the delete (``"unknown"``) and log the board DB that failed, so one broken
    sibling DB is not reported as a live sharer.
    """
    try:
        key = _path_key(Path(path).expanduser().resolve(strict=False))
    except OSError as exc:
        _kb._log.warning("Cannot resolve workspace %s for task %s: %s", path, task_id, exc)
        return "unknown"
    if not key:
        return None
    try:
        if _conn_uses_path(conn, task_id, key):
            return "shared"
    except sqlite3.Error as exc:
        _kb._log.warning("Cannot read live workspaces for task %s: %s", task_id, exc)
        return "unknown"
    try:
        siblings = _sibling_board_db_files(conn)
    except OSError as exc:
        _kb._log.warning("Cannot list kanban boards for task %s: %s", task_id, exc)
        return "unknown"
    for db_file in siblings:
        try:
            if _other_board_uses_path(db_file, task_id, key):
                return "shared"
        except (OSError, sqlite3.Error) as exc:
            _kb._log.warning(
                "Cannot read board db %s for task %s: %s", db_file, task_id, exc,
            )
            return "unknown"
    return None


def _defer_shared_workspace_cleanup(
    conn: sqlite3.Connection, task_id: str, path: Path | str
) -> bool:
    """Skip removal and record why, when *path* may still be used by a live task."""
    reason = _workspace_in_use_by_other(conn, task_id, path)
    if reason is None:
        return False
    if reason == "shared":
        _kb._log.warning(
            "Deferring workspace cleanup for task %s: %s is still used by "
            "another non-terminal task",
            task_id, path,
        )
    else:
        _kb._log.warning(
            "Deferring workspace cleanup for task %s: cannot tell whether "
            "another task still uses %s",
            task_id, path,
        )
    try:
        _kb._append_event(
            conn, task_id, "workspace_cleanup_deferred_shared",
            {"path": str(path), "reason": reason},
        )
    except sqlite3.Error:
        pass
    return True


def _defer_shared_worktree_cleanup(
    conn: sqlite3.Connection, task_id: str, path: Path | str
) -> bool:
    """Defer removing a linked worktree another live task may still use.

    Only a real linked worktree is ever removed, so the sharing scan runs just
    for those.
    """
    wt = Path(path).expanduser()
    return (
        wt.is_dir()
        and _is_linked_worktree_checkout(wt)
        and _defer_shared_workspace_cleanup(conn, task_id, path)
    )


def _lexical_path(path: Path | str) -> Path:
    """Absolute, ``..``-collapsed, NFC form of *path* WITHOUT following symlinks."""
    return Path(_path_key(os.path.abspath(path)))


def _dotenv_workspaces_root() -> Optional[Path]:
    """Scratch root named in the install-home ``.env``, not the worker pin.

    Cleanup runs in the worker. ``HERMES_HOME`` is the profile, whose
    ``.env`` does not set ``HERMES_KANBAN_WORKSPACES_ROOT``. The spawn pin
    sets that name in the process env to a board workspaces dir.
    ``get_env_value_prefer_dotenv`` reads the profile file, then that pin,
    and never the install-home file the folder was created under.
    """
    try:
        from agent.secret_scope import load_env_file
        from hermes_constants import get_default_hermes_root

        install = get_default_hermes_root()
        raw = (
            load_env_file(install / ".env").get("HERMES_KANBAN_WORKSPACES_ROOT")
            or ""
        ).strip()
    except Exception:
        return None
    if not raw:
        return None
    return Path(raw).expanduser()


def _managed_scratch_path_info(p: Path) -> tuple[bool, Optional[str]]:
    """Return whether *p* is managed scratch storage and the matching board.

    *p* must be strictly below a managed root both after resolving symlinks
    AND lexically (as spelled, without resolving). Resolved containment alone
    is not enough: when a root is itself a symlink to a broad directory
    (relocated storage, or a planted link), every path inside the link target
    would resolve "under" the root, so a scratch task naming such a path
    directly would get it rmtree'd. Tasks created through the root are spelled
    through it, so the lexical check keeps them managed. A root's lexical form
    is accepted both as configured and with its anchor (kanban home, or the
    override's parent) resolved, so a process spelling a symlinked home by its
    real path still matches; the managed ``kanban/.../workspaces`` components
    themselves are never resolved for the lexical check.
    """
    try:
        p_abs = p.resolve(strict=False)
    except OSError:
        return False, None
    p_lex = _lexical_path(p)
    # (resolved root, lexical spellings of the root, board)
    roots: list[tuple[Path, tuple[Path, ...], Optional[str]]] = []

    def _add_root(
        anchor: Path, anchor_real: Path, parts: tuple[str, ...], board: Optional[str]
    ) -> None:
        root = anchor.joinpath(*parts)
        with contextlib.suppress(OSError):
            roots.append((
                root.resolve(strict=False),
                (_lexical_path(root), _lexical_path(anchor_real.joinpath(*parts))),
                board,
            ))

    override = os.environ.get("HERMES_KANBAN_WORKSPACES_ROOT", "").strip()
    if override:
        override_root = Path(override).expanduser()
        with contextlib.suppress(OSError):
            override_parent = override_root.parent
            _add_root(
                override_parent,
                override_parent.resolve(strict=False),
                (override_root.name,),
                None,
            )
    # The worker pin above can name a board dir. The folder may still live
    # under the root named in the install-home .env, which is the root
    # creation used. A profile .env does not carry that value.
    configured = _dotenv_workspaces_root()
    if configured is not None and _path_key(configured) != _path_key(override):
        with contextlib.suppress(OSError):
            configured_parent = configured.parent
            _add_root(
                configured_parent,
                configured_parent.resolve(strict=False),
                (configured.name,),
                None,
            )
    try:
        home = _kb.kanban_home()
        # Resolve the shared anchor once, not once per board root.
        home_real = home.resolve(strict=False)
    except OSError:
        home = None
    if home is not None:
        _add_root(home, home_real, ("kanban", "workspaces"), _kb.DEFAULT_BOARD)
        entries: list[Path] = []
        with contextlib.suppress(OSError):
            entries = list((home / "kanban" / "boards").resolve(strict=False).iterdir())
        for entry in entries:
            with contextlib.suppress(OSError):
                if entry.is_dir():
                    _add_root(
                        home, home_real, ("kanban", "boards", entry.name, "workspaces"), entry.name
                    )
    for root, lexical_roots, board in roots:
        if p_abs == root:
            continue
        try:
            if p_abs.is_relative_to(root) and any(
                p_lex != lex and p_lex.is_relative_to(lex) for lex in lexical_roots
            ):
                return True, board
        except ValueError:
            continue
    return False, None


def _scratch_workspace(conn: sqlite3.Connection, task_id: str) -> Optional[Path]:
    """Expanded ``workspace_path`` when the task uses a scratch workspace, else ``None``."""
    row = conn.execute(
        "SELECT workspace_kind, workspace_path FROM tasks WHERE id = ?",
        (task_id,),
    ).fetchone()
    if not row or row["workspace_kind"] != "scratch" or not row["workspace_path"]:
        return None
    return Path(row["workspace_path"]).expanduser()


def _is_managed_scratch_path(p: Path) -> bool:
    """True iff *p* is a STRICT descendant of a kanban-managed ``workspaces/``
    root (``HERMES_KANBAN_WORKSPACES_ROOT`` in the process env, the same
    variable in the install-home ``.env`` even when the worker pin names a
    board dir or is unset, ``<kanban_home>/kanban/workspaces``,
    or ``<kanban_home>/kanban/boards/<slug>/workspaces``). A path equal to a
    root is not managed (deleting it would wipe every task's scratch dir);
    ``<kanban_home>/kanban``, ``.../logs`` and ``.../boards/<slug>`` hold
    Hermes' own DB and metadata. :func:`_cleanup_workspace` refuses
    ``rmtree`` outside managed storage — a board ``default_workdir`` on a real
    source tree paired with ``workspace_kind='scratch'`` would otherwise make
    task completion delete user data.

    See #28818.
    """
    return _managed_scratch_path_info(p)[0]


def _cleanup_workspace(conn: sqlite3.Connection, task_id: str) -> None:
    """Remove a task's scratch workspace dir and kill its stale tmux session.
    Called from :func:`complete_task` after the transaction commits; best-effort
    so cleanup never blocks completion. ``scratch`` is removed; ``worktree``
    only when provably free of work (clean tree, every commit reachable from a
    remote-tracking ref); ``dir`` is intentionally preserved."""
    try:
        row = conn.execute(_WORKSPACE_ROW_SQL, (task_id,)).fetchone()
        if not row:
            return
        kind: Optional[str] = row["workspace_kind"]
        path: Optional[str] = row["workspace_path"]
        if kind not in _REMOVABLE_KINDS or not path:
            # Not removable itself, but completing may still unblock a deferred
            # parent scratch cleanup (e.g. a 'dir' child of a scratch parent).
            # See #33774.
            _try_cleanup_parent_workspaces(conn, task_id)
            return
        # Defer while any child is not yet terminal so it can still read
        # handoff artifacts from this workspace.
        if _has_active_children(conn, task_id):
            _kb._log.debug(
                "Deferring %s workspace cleanup for task %s: "
                "active children still need workspace at %s",
                kind, task_id, path,
            )
            return
        # Kill the (dead) tmux worker session BEFORE removing a worktree so a
        # lingering worker never has its cwd deleted from under it.
        if kind == "worktree":
            _cleanup_worker_tmux(conn, task_id)
            if not _defer_shared_worktree_cleanup(conn, task_id, path):
                _cleanup_worktree_workspace(task_id, path, row["branch_name"], conn=conn)
            _try_cleanup_parent_workspaces(conn, task_id)
            return
        wp = Path(path)
        if wp.is_dir():
            # Containment guard: a board's ``default_workdir`` can pair
            # ``workspace_kind='scratch'`` with a user path pointing at a real
            # source tree; without this, completion would rmtree the user's data.
            # See #28818. Containment runs first so an unmanaged dir that is
            # never removed does not pay for (or log) the shared-use scan.
            if _is_managed_scratch_path(wp):
                if not _defer_shared_workspace_cleanup(conn, task_id, path):
                    release_lsp_clients(str(wp))
                    shutil.rmtree(wp, ignore_errors=True)
                    _kb._log.debug("Removed scratch workspace: %s", wp)
            else:
                _kb._log.warning(
                    "Refusing to remove out-of-scratch workspace for task %s: %s "
                    "(workspace_kind='scratch' but path is outside any "
                    "kanban-managed workspaces root)",
                    task_id, wp,
                )
        # Kill the owning worker's tmux session if it is now dead, then let any
        # parent whose children are all done run its deferred cleanup.
        _cleanup_worker_tmux(conn, task_id)
        # After cleaning up this task's workspace, check if any parent tasks now have all children done —
        # their deferred cleanup can proceed (#33774).
        _try_cleanup_parent_workspaces(conn, task_id)
    except Exception:
        pass  # best-effort — never block completion


def _emit_workspace_event(
    conn: Optional[sqlite3.Connection], task_id: str, kind: str, payload: dict
) -> None:
    """Record a workspace decision on the card (best-effort, never raises)."""
    if conn is None:
        return
    try:
        with _kb.write_txn(conn):
            _kb._append_event(conn, task_id, kind, payload)
    except Exception:
        pass


def _live_paths_under(conn: sqlite3.Connection, prefix_key: str) -> bool:
    """Whether a live card on this board or a sibling board sits inside *prefix_key*.

    Every non-terminal card keeps a claim on its ``workspace_path`` even before
    the tree exists: ``create_task`` records the path (and ``.repo-path``) at
    create time, and dispatch materialises the tree later. A board set that
    cannot be read counts as "still needed" — a folder kept for nothing costs
    a few bytes, a folder taken from a waiting card strands it until someone
    edits the row by hand.
    """
    def _row_inside(connection: sqlite3.Connection) -> bool:
        for row in connection.execute(_ANY_LIVE_PATHS_SQL).fetchall():
            raw = row[0]
            if not raw:
                continue
            try:
                key = _path_key(Path(raw).expanduser().resolve(strict=False))
            except OSError:
                return True
            if key == prefix_key or key.startswith(prefix_key + os.sep):
                return True
        return False

    try:
        if _row_inside(conn):
            return True
    except sqlite3.Error:
        return True
    try:
        siblings = _sibling_board_db_files(conn)
    except OSError:
        return True
    for db_file in siblings:
        try:
            other = sqlite3.connect(db_file.as_uri() + "?mode=ro", uri=True, timeout=1.0)
        except (OSError, sqlite3.Error):
            return True
        try:
            other.row_factory = sqlite3.Row
            if _row_inside(other):
                return True
        except sqlite3.Error:
            return True
        finally:
            other.close()
    return False


def _prune_worktree_root_parent(path: Path, conn: Optional[sqlite3.Connection] = None) -> None:
    """Clear a removed tree's leftover markers, then drop its folder only if unused.

    ``.repo-path`` names the checkout a ``<root>/<repo-slug>`` folder belongs to,
    and ``create_task`` writes it when the card is created — the tree itself is
    not materialised until dispatch. A card waiting on its parents therefore has
    a ``workspace_path`` in this folder and nothing on disk, so the marker (and
    the folder) must stand while any live card points inside it, or the next
    dispatch cannot find the repo to rebuild the tree. A ``<task-id>.board``
    marker whose tree is gone is a ghost and is cleared; a folder holding
    anything else, or one that cannot be proven unused, is never removed.
    """
    root = configured_worktree_root()
    if root is None:
        return
    try:
        folder = path.parent
        folder_key = _path_key(folder.resolve(strict=False))
        root_key = _path_key(root.resolve(strict=False))
        if folder_key == root_key or not folder_key.startswith(root_key + os.sep):
            return
        entries = list(folder.iterdir())
        # Ghost board markers: a ``<task-id>.board`` whose tree is gone. Cleared
        # even beside a live tree — the marker names an owner that no longer
        # exists, and the next dispatch writes it again.
        for entry in entries:
            if (
                entry.name == _WORKTREE_ROOT_MARKER
                or not entry.is_file()
                or not entry.name.endswith(_WORKTREE_BOARD_MARKER_SUFFIX)
            ):
                continue
            if (folder / entry.name[: -len(_WORKTREE_BOARD_MARKER_SUFFIX)]).exists():
                continue  # the marker still has its tree
            with contextlib.suppress(OSError):
                entry.unlink()
        # Re-list: a cleared ghost is gone from disk but not from ``entries``,
        # and the guard below reads live state.
        entries = list(folder.iterdir())
        if any(not _is_worktree_bookkeeping(entry) for entry in entries):
            return
        if conn is None or _live_paths_under(conn, folder_key):
            return
        with contextlib.suppress(OSError):
            (folder / _WORKTREE_ROOT_MARKER).unlink()
        folder.rmdir()  # OSError (and so the except below) when anything remains
    except (OSError, ValueError):
        pass


def _cleanup_worktree_workspace(
    task_id: str,
    path: str,
    branch_name: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> bool:
    """Remove a finished card's linked git worktree; whether the directory is gone.

    Removal requires every commit reachable from a remote-tracking ref AND no
    uncommitted edit to a tracked file; either one keeps the tree and the card
    records why (``workspace_worktree_kept``). Untracked files are not work:
    counting an agent's build output as "dirty" pinned five finished worktrees
    inside the C: checkouts for days (2026-12-05), so a tree whose only local
    state is untracked is removed with ``--force`` and the discard is recorded
    (``workspace_worktree_removed``). The auto-generated ``wt/<task-id>`` branch
    is deleted with it; custom branches are kept. Best-effort — never blocks
    completion.
    """
    try:
        from hermes_cli.worktree_ops import (
            _worktree_has_unpushed_commits,
            worktree_change_profile,
        )
    except Exception:
        return False  # CLI safety predicates unavailable — preserve
    try:
        wp = Path(path).expanduser()
        if not wp.is_dir():
            return True  # nothing left behind
        common = _git_common_dir(wp)
        if common is None or common.name != ".git":
            return False  # not a linked worktree of a normal repo — never guess
        repo_root = common.parent
        if _path_key(wp.resolve(strict=False)) == _path_key(repo_root.resolve(strict=False)):
            return False  # never remove the main checkout
        has_tracked_changes, untracked = worktree_change_profile(str(wp), str(repo_root))
        if has_tracked_changes:
            _kb._log.info(
                "Preserving worktree for task %s: uncommitted edits to tracked files at %s",
                task_id, wp,
            )
            _emit_workspace_event(conn, task_id, "workspace_worktree_kept", {
                "path": str(wp), "reason": "uncommitted tracked changes",
            })
            return False
        if _worktree_has_unpushed_commits(str(wp)):
            _kb._log.info(
                "Preserving worktree for task %s: unpushed commits at %s",
                task_id, wp,
            )
            _emit_workspace_event(conn, task_id, "workspace_worktree_kept", {
                "path": str(wp), "reason": "unpushed commits",
            })
            return False
        # Windows cannot delete a directory while this process has its current
        # directory inside it. Completed workers normally run from their own
        # linked worktree, so move this process back to the main checkout
        # before asking Git to remove the worktree.
        worktree_path = wp.resolve(strict=False)
        try:
            cwd = Path.cwd().resolve(strict=False)
        except OSError:
            # cwd was already deleted (a scratch-kind child's own workspace is
            # rmtree'd before this deferred parent cleanup runs, #33774). A
            # dead cwd cannot hold the worktree open, so leaving it is safe.
            cwd = None
        if cwd is None or cwd == worktree_path or cwd.is_relative_to(worktree_path):
            try:
                os.chdir(repo_root)
            except OSError as exc:
                _kb._log.warning(
                    "Preserving worktree for task %s: cannot leave %s for %s: %s",
                    task_id, cwd or "<deleted cwd>", repo_root, exc,
                )
                return False
        release_lsp_clients(str(worktree_path))
        # Try git's own guard first. It runs under the user's git config, so it can
        # refuse a tree whose only "change" is line endings (core.autocrlf on a CRLF
        # checkout) — the check above already cleared that. If it refuses, look once
        # more, right before the destructive step, and only then override the guard.
        remove_args = ["worktree", "remove", str(wp)]
        result = _git(repo_root, *remove_args, timeout=60)
        if result.returncode != 0:
            # Windows can retain a directory handle briefly after cwd changes.
            time.sleep(0.1)
            result = _git(repo_root, *remove_args, timeout=60)
        if result.returncode != 0 and not has_tracked_changes:
            recheck_tracked, recheck_untracked = worktree_change_profile(str(wp), str(repo_root))
            if recheck_tracked:
                _kb._log.info(
                    "Preserving worktree for task %s: tracked edits appeared at %s", task_id, wp,
                )
                _emit_workspace_event(conn, task_id, "workspace_worktree_kept", {
                    "path": str(wp), "reason": "uncommitted tracked changes",
                })
                return False
            untracked = untracked or recheck_untracked
            remove_args.append("--force")
            result = _git(repo_root, *remove_args, timeout=60)
        if result.returncode != 0:
            _kb._log.warning(
                "git worktree remove failed for task %s at %s: %s",
                task_id, wp, (result.stderr or result.stdout or "").strip(),
            )
            return False
        _kb._log.debug("Removed worktree workspace: %s", wp)
        _remove_worktree_board_marker(worktree_path)
        if untracked:
            _emit_workspace_event(conn, task_id, "workspace_worktree_removed", {
                "path": str(wp), "discarded_untracked": len(untracked),
            })
        branch = (branch_name or "").strip() or f"wt/{task_id}"
        if branch.startswith("wt/"):
            _git(repo_root, "branch", "-D", branch, timeout=30)
        _prune_worktree_root_parent(worktree_path, conn)
        return True
    except Exception:
        return False  # best-effort — never block completion


def sweep_worktree_root(conn: sqlite3.Connection) -> int:
    """Reap trees under ``kanban.worktree_root`` whose card is gone or already finished.

    The configured root is Hermes-owned space, so this is the backstop for the paths
    the completion hook never sees: a worktree whose task row was deleted, or whose
    dispatch died before the card reached a terminal status. Same safety rule as
    completion — unpushed commits or uncommitted tracked edits keep the tree. A
    directory is only touched when git confirms it is a linked worktree. Returns the
    number of directories removed.

    Ownership is not "a row in this database". Boards share one root and the
    layout ``<root>/<repo-slug>/<task-id>`` names no board, so another board's
    live tree looks exactly like an orphan from here. The marker beside each
    tree names its board: a tree of another board is left whatever the rows say,
    and a tree with no marker (materialised before the marker existed) is only
    reaped when no live card on any board points at it.
    """
    root = configured_worktree_root()
    if root is None or not root.is_dir():
        return 0
    board = _board_for_conn(conn)
    removed = 0
    try:
        for slug_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            for wt in sorted(p for p in slug_dir.iterdir() if p.is_dir()):
                if not _is_linked_worktree_checkout(wt):
                    continue
                owner = _read_worktree_board_marker(wt)
                if owner is not None and owner != board:
                    continue  # another board's tree: its rows are not in this DB
                row = conn.execute(_WORKSPACE_ROW_SQL, (wt.name,)).fetchone()
                finished = row is not None and conn.execute(
                    "SELECT 1 FROM tasks WHERE id = ? AND status IN " + _TERMINAL_STATUSES_SQL,
                    (wt.name,),
                ).fetchone() is not None
                if row is not None and not finished:
                    continue  # a live or queued card still owns its tree
                # The folder name names one card, but sibling cards can point at
                # the same tree (decompose children inherit the parent's path, and
                # another board may too). Same predicate completion uses: a live
                # sharer, or a board set we cannot read, keeps the tree.
                if _defer_shared_worktree_cleanup(conn, wt.name, wt):
                    continue
                branch_name = row["branch_name"] if row is not None else None
                if _cleanup_worktree_workspace(wt.name, str(wt), branch_name, conn=conn):
                    if not wt.exists():
                        removed += 1
    except Exception:
        pass  # best-effort backstop
    return removed


def _try_cleanup_parent_workspaces(conn: sqlite3.Connection, task_id: str) -> None:
    """Run the deferred cleanup of any parent scratch/worktree workspace whose
    children are now all done/archived/failed/cancelled (called after each
    child completes).

    See #33774.
    """
    try:
        parents = conn.execute(
            "SELECT parent_id FROM task_links WHERE child_id = ?",
            (task_id,),
        ).fetchall()
        for (parent_id,) in parents:
            row = conn.execute(_WORKSPACE_ROW_SQL, (parent_id,)).fetchone()
            if (
                not row
                or row["workspace_kind"] not in _REMOVABLE_KINDS
                or not row["workspace_path"]
                or not _is_terminal_task(conn, parent_id)
                or _has_active_children(conn, parent_id)
            ):
                continue
            ws_path = row["workspace_path"]
            if row["workspace_kind"] == "worktree":
                if _defer_shared_worktree_cleanup(conn, parent_id, ws_path):
                    continue
                _cleanup_worktree_workspace(parent_id, ws_path, row["branch_name"], conn=conn)
                continue
            wp = Path(ws_path)
            if not wp.is_dir():
                continue
            if _is_managed_scratch_path(wp):
                if _defer_shared_workspace_cleanup(conn, parent_id, ws_path):
                    continue
                release_lsp_clients(str(wp))
                shutil.rmtree(wp, ignore_errors=True)
                _kb._log.debug("Deferred cleanup: removed parent %s scratch workspace: %s", parent_id, wp)
    except Exception:
        pass  # best-effort


def _cleanup_worker_tmux(conn: sqlite3.Connection, task_id: str) -> None:
    """Kill the tmux session associated with a task's assignee, if dead."""
    try:
        row = conn.execute(
            "SELECT assignee FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if not row or not row["assignee"]:
            return
        # Workers named swarm1-12 use tmux sessions named swarm-swarm1 etc.
        session = f"swarm-{row['assignee']}"
        out = subprocess.run(
            ["tmux", "list-panes", "-t", session, "-F", "#{pane_dead}"],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
            check=False,
        )
        if out.stdout.strip() == "1":
            subprocess.run(["tmux", "kill-session", "-t", session], capture_output=True, timeout=5, check=False)
            _kb._log.debug("Killed stale tmux session: %s", session)
    except Exception:
        pass  # best-effort — never block completion


_SCRATCH_TIP_SENTINEL_NAME = ".scratch_tip_shown"


_SCRATCH_TIP_MESSAGE = (
    "scratch workspaces are ephemeral — they're deleted when the task "
    "completes. Use --workspace worktree: (git worktree) or "
    "--workspace dir:/abs/path (existing dir) to preserve worker output."
)


def _scratch_tip_sentinel_path() -> Path:
    """Path to the per-install scratch-workspace-tip sentinel file."""
    return _kb.kanban_home() / _SCRATCH_TIP_SENTINEL_NAME


def _scratch_tip_shown() -> bool:
    """True iff the scratch-workspace tip was already emitted on this install.
    Best-effort — any error re-emits, the safer failure mode for a help message."""
    try:
        return _scratch_tip_sentinel_path().exists()
    except OSError:
        return False


def _mark_scratch_tip_shown() -> None:
    """Touch the sentinel so future scratch workspaces stay silent. Best-effort:
    a failure means the tip may appear once more, preferable to crashing dispatch."""
    try:
        path = _scratch_tip_sentinel_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
    except OSError:
        pass


def _maybe_emit_scratch_tip(
    conn: sqlite3.Connection,
    task_id: str,
    workspace_kind: Optional[str],
) -> None:
    """Emit the first-use scratch-workspace tip once per install, right after a
    scratch workspace is materialized. No-op for ``worktree``/``dir`` (preserved
    by design) and once the sentinel exists."""
    if (workspace_kind or "scratch") != "scratch" or _scratch_tip_shown():
        return
    try:
        _kb._log.warning("kanban: %s (task %s)", _SCRATCH_TIP_MESSAGE, task_id)
        with _kb.write_txn(conn):
            _kb._append_event(
                conn, task_id, "tip_scratch_workspace",
                {"message": _SCRATCH_TIP_MESSAGE},
            )
    except Exception:
        # Best-effort — never block the spawn loop over a help message.
        pass
    finally:
        _mark_scratch_tip_shown()


# ---------------------------------------------------------------------------
# Workspace resolution
# ---------------------------------------------------------------------------

def _git_toplevel(path: Path) -> Optional[Path]:
    """Return the git toplevel containing ``path``, or ``None`` if not in a repo."""
    out = _kb._git_out(path, "rev-parse", "--show-toplevel")
    if out is None:
        return None
    try:
        return Path(out).expanduser().resolve()
    except Exception:
        return Path(out).expanduser()


def _git_branch_exists(repo_root: Path, branch_name: str) -> bool:
    try:
        result = _git(repo_root, "show-ref", "--verify", f"refs/heads/{branch_name}", timeout=30)
    except Exception:
        return False
    return result.returncode == 0


def _git_abs_path(path: Path, flag: str) -> Optional[Path]:
    out = _kb._git_out(path, "rev-parse", "--path-format=absolute", flag)
    return Path(out).expanduser().resolve(strict=False) if out else None


def _git_common_dir(path: Path) -> Optional[Path]:
    return _git_abs_path(path, "--git-common-dir")


def _git_current_branch(path: Path) -> Optional[str]:
    return _kb._git_out(path, "branch", "--show-current")


def _is_linked_worktree_checkout(path: Path) -> bool:
    """True when *path* is a linked worktree (git-dir differs from common-dir).

    One ``rev-parse`` call answers both directories.
    """
    out = _kb._git_out(
        path, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"
    )
    lines = out.splitlines() if out else []
    return len(lines) == 2 and (
        Path(lines[0]).resolve(strict=False) != Path(lines[1]).resolve(strict=False)
    )


def _nearest_existing_path(path: Path) -> Path:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _repo_root_for_worktree_target(path: Path) -> Optional[Path]:
    current = _nearest_existing_path(path).resolve(strict=False)
    while True:
        repo_root = _git_toplevel(current)
        if repo_root is not None:
            return repo_root
        if current == current.parent:
            return None
        current = current.parent


def _ensure_git_worktree(
    repo_root: Path, target: Path, branch_name: str, *, board: Optional[str] = None
) -> None:
    """Materialize ``target`` as a linked git worktree under ``repo_root``."""
    target = target.expanduser()
    repo_common = _git_common_dir(repo_root)
    if target.exists() and repo_common is not None and _path_key(_git_common_dir(target)) == _path_key(repo_common):
        write_worktree_board_marker(target, board)  # adopt a pre-marker tree
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    write_worktree_root_marker(target.parent, repo_root)
    write_worktree_board_marker(target, board)
    if _git_branch_exists(repo_root, branch_name):
        args = ["worktree", "add", str(target), branch_name]
    else:
        args = ["worktree", "add", "-b", branch_name, str(target), "HEAD"]
    result = _git(repo_root, *args, timeout=60)
    if result.returncode != 0:
        stderr = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            f"git worktree add failed for {target} on branch {branch_name}: {stderr}"
        )


_SETTING_WORKTREE_ROOT = "kanban.worktree_root"
_WORKTREE_ROOT_MARKER = ".repo-path"
# A root tree's folder name is ``<task-id>``; the layout records no board. The
# marker beside the tree (the slug folder, next to ``.repo-path``) carries the
# board that owns it, so a sweep on one board can never read another board's
# live tree as an orphan.
_WORKTREE_BOARD_MARKER_SUFFIX = ".board"


def _worktree_board_marker(tree_path: Path) -> Path:
    return Path(tree_path).parent / (Path(tree_path).name + _WORKTREE_BOARD_MARKER_SUFFIX)


def write_worktree_board_marker(tree_path: Path, board: Optional[str] = None) -> None:
    """Record which board owns the tree at *tree_path* (best-effort).

    Written beside the tree rather than inside it, so the checkout stays clean.
    Only inside the configured root: a repo-local ``.worktrees`` folder is not
    swept, so it needs no owner.
    """
    root = configured_worktree_root()
    if root is None:
        return
    try:
        target = Path(tree_path).expanduser()
        if not _path_key(target.parent.resolve(strict=False)).startswith(
            _path_key(root.resolve(strict=False)) + os.sep
        ):
            return
        slug = (board or _kb.get_current_board() or "").strip()
        if not slug:
            return
        marker = _worktree_board_marker(target)
        try:
            if marker.read_text(encoding="utf-8").strip() == slug:
                return
        except OSError:
            pass
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(slug + "\n", encoding="utf-8")
    except OSError:
        pass  # best-effort: a live tree is still owned by its row


def _read_worktree_board_marker(tree_path: Path) -> Optional[str]:
    """Board that owns *tree_path*, or ``None`` when no usable marker is there.

    ``None`` covers a tree materialised before this marker existed; the sweep
    then falls back to asking every board whether a live card points at it.
    """
    try:
        text = _worktree_board_marker(tree_path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text or None


def _remove_worktree_board_marker(tree_path: Path) -> None:
    with contextlib.suppress(OSError):
        _worktree_board_marker(tree_path).unlink()


def _is_worktree_bookkeeping(entry: Path) -> bool:
    """Marker files a ``<root>/<repo-slug>`` folder may hold besides its trees."""
    return entry.name == _WORKTREE_ROOT_MARKER or (
        entry.is_file() and entry.name.endswith(_WORKTREE_BOARD_MARKER_SUFFIX)
    )


def write_worktree_root_marker(directory: Path, repo_root: Path) -> None:
    """Record which checkout a ``<root>/<repo-slug>`` folder belongs to.

    The folder name says ``Force_2.1`` and nothing else; when a card's tree has been
    removed and dispatch has to rebuild it, this marker is how the repo is found again
    (a live tree also answers via its link metadata). Only written inside the
    configured root, so a repo-local ``.worktrees`` folder is untouched.
    """
    root = configured_worktree_root()
    if root is None:
        return
    try:
        if not _path_key(directory.resolve(strict=False)).startswith(
            _path_key(root.resolve(strict=False)) + os.sep
        ):
            return
        marker = directory / _WORKTREE_ROOT_MARKER
        line = str(Path(repo_root).resolve(strict=False))
        try:
            if marker.read_text(encoding="utf-8").strip() == line:
                return
        except OSError:
            pass
        directory.mkdir(parents=True, exist_ok=True)
        marker.write_text(line + "\n", encoding="utf-8")
    except OSError:
        pass  # best-effort: a live tree needs no marker


def _repo_anchor_for_root_dir(directory: Path) -> Optional[Path]:
    """Repo behind a ``<root>/<repo-slug>`` folder, from its marker file.

    ``None`` for anything outside the configured root or without a usable marker.
    """
    root = configured_worktree_root()
    if root is None:
        return None
    try:
        if not _path_key(directory.resolve(strict=False)).startswith(
            _path_key(root.resolve(strict=False)) + os.sep
        ):
            return None
        text = (directory / _WORKTREE_ROOT_MARKER).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text:
        return None
    repo = Path(text)
    if not repo.is_absolute() or not repo.is_dir():
        return None
    return _git_toplevel(repo)


def configured_worktree_root() -> Optional[Path]:
    """``kanban.worktree_root`` as an absolute path, or ``None`` when off.

    NULL/blank means off: card worktrees keep landing in ``<repo>/.worktrees/<task-id>``.
    A relative value is refused rather than resolved against the dispatcher's CWD —
    guessing a drive is how card worktrees ended up inside the C: checkouts.
    """
    try:
        from hermes_cli.config import load_config_readonly

        raw = (load_config_readonly() or {}).get("kanban", {}).get("worktree_root")
    except Exception:
        return None
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    root = Path(text).expanduser()
    if not root.is_absolute():
        _kb._log.warning(
            "%s must be an absolute path; ignoring %r and keeping card worktrees "
            "inside their repos", _SETTING_WORKTREE_ROOT, text,
        )
        return None
    return root


def worktree_path_for(repo_root: Path, task_id: str) -> Path:
    """Where this card's worktree belongs for *repo_root*.

    ``<kanban.worktree_root>/<repo-slug>/<task-id>`` when the setting is on, else the
    repo-local ``<repo>/.worktrees/<task-id>`` it has always used.
    """
    root = configured_worktree_root()
    if root is None:
        return Path(repo_root) / ".worktrees" / task_id
    return root / Path(repo_root).name / task_id


def _anchored_worktree(
    repo_root: Path, task_id: str, branch_name: str, *, board: Optional[str] = None
) -> tuple[Path, str]:
    """Materialize the card's worktree (see :func:`worktree_path_for`)."""
    target = worktree_path_for(repo_root, task_id)
    _ensure_git_worktree(repo_root, target, branch_name, board=board)
    return target, branch_name


def _resolve_worktree_workspace(task: Task, *, board: Optional[str] = None) -> tuple[Path, str]:
    """Resolve + materialize a linked git worktree for ``task``. With no
    ``task.workspace_path`` the anchor is the board's ``default_workdir`` so
    every worktree lands under a board-owned repo (``<repo>/.worktrees/<id>``)
    instead of the dispatcher's incidental CWD (whatever dir the gateway was
    launched from); with no anchor configured we fail loudly rather than guess."""
    branch_name = (task.branch_name or "").strip() or f"wt/{task.id}"
    if not task.workspace_path:
        board_slug = board if board else _kb.get_current_board()
        board_default = (_kb.read_board_metadata(board_slug).get("default_workdir") or "").strip()
        if not board_default:
            raise ValueError(
                f"task {task.id} has workspace_kind=worktree but no workspace_path, "
                f"and board {board_slug!r} has no default_workdir set. Set a board "
                "default workdir (a git repo) or create the task with "
                "--workspace worktree:<absolute-repo-path>."
            )
        anchor = Path(board_default).expanduser()
        if not anchor.is_absolute():
            raise ValueError(
                f"board {board_slug!r} default_workdir {board_default!r} is not "
                "absolute; use an absolute path to a git repo"
            )
        repo_root = _git_toplevel(anchor)
        if repo_root is None:
            raise ValueError(
                f"task {task.id} has workspace_kind=worktree but board "
                f"{board_slug!r} default_workdir {board_default!r} is not inside a git repo"
            )
        return _anchored_worktree(repo_root, task.id, branch_name, board=board)

    requested = Path(task.workspace_path).expanduser()
    if not requested.is_absolute():
        raise ValueError(
            f"task {task.id} has non-absolute worktree path "
            f"{task.workspace_path!r}; use an absolute path"
        )
    requested_resolved = requested.resolve(strict=False)

    if requested.exists() and _is_linked_worktree_checkout(requested):
        actual_branch = _git_current_branch(requested)
        if actual_branch == branch_name:
            return requested_resolved, actual_branch
        # The requested path is an existing checkout of a DIFFERENT task's
        # branch (decompose children inherit the root's workspace_path
        # verbatim, so siblings all point here). Reusing it would run this task
        # on the other task's branch — silent cross-task provenance corruption,
        # unsafe under concurrency — so fall back to our own worktree.
        fallback_root = _repo_root_for_worktree_target(requested.parent) or _repo_anchor_for_root_dir(
            requested.parent
        )
        if fallback_root is not None:
            fallback = worktree_path_for(fallback_root, task.id)
            if _path_key(fallback.resolve(strict=False)) != _path_key(requested_resolved):
                _ensure_git_worktree(fallback_root, fallback, branch_name, board=board)
                return fallback.resolve(strict=False), branch_name
        # No repo to anchor a fallback on (or the occupied path IS this task's
        # own canonical worktree): keep the legacy reuse rather than fail dispatch.
        return requested_resolved, actual_branch or branch_name

    repo_root = _git_toplevel(requested)
    if repo_root is not None and _path_key(requested_resolved) == _path_key(repo_root):
        return _anchored_worktree(repo_root, task.id, branch_name, board=board)

    repo_root = _repo_root_for_worktree_target(requested.parent)
    if repo_root is None:
        # A path under kanban.worktree_root keeps no repo in its own ancestry; the
        # slug folder records the checkout it belongs to.
        repo_root = _repo_anchor_for_root_dir(requested.parent)
    if repo_root is None:
        raise ValueError(
            f"task {task.id} worktree path {task.workspace_path!r} is not inside a git repo "
            "and does not point at a git repo root"
        )
    _ensure_git_worktree(repo_root, requested, branch_name, board=board)
    return requested, branch_name


def resolve_workspace(task: Task, *, board: Optional[str] = None) -> Path:
    """Resolve (and create if needed) the workspace for a task.

    ``scratch``: ``<board-root>/workspaces/<id>/`` — path-stable across the
    dispatcher and every profile worker. ``dir``: ``workspace_path``, created
    if missing; MUST be absolute (relative paths would resolve against the
    dispatcher's CWD — confused-deputy traversal). ``worktree``: a linked git
    worktree; a repo-root ``workspace_path`` anchors ``<repo>/.worktrees/<id>``,
    a concrete path is created/reused, none -> the board's ``default_workdir``
    (raises if unset rather than guessing). Persist via ``set_workspace_path``.
    """
    kind = task.workspace_kind or "scratch"
    if kind == "worktree":
        return _resolve_worktree_workspace(task, board=board)[0]
    if kind == "scratch" and not task.workspace_path:
        p = _kb.workspaces_root(board=board) / task.id
    elif kind == "scratch":
        # Legacy explicit-path scratch tasks get the same absolute-path guard
        # as dir: — same threat model.
        p = Path(task.workspace_path).expanduser()
        if not p.is_absolute():
            raise ValueError(
                f"task {task.id} has non-absolute workspace_path "
                f"{task.workspace_path!r}; workspace paths must be absolute"
            )
    elif kind == "dir":
        if not task.workspace_path:
            raise ValueError(f"task {task.id} has workspace_kind=dir but no workspace_path")
        p = Path(task.workspace_path).expanduser()
        if not p.is_absolute():
            raise ValueError(
                f"task {task.id} has non-absolute workspace_path "
                f"{task.workspace_path!r}; use an absolute path "
                f"(relative paths are ambiguous against the dispatcher's CWD)"
            )
    else:
        raise ValueError(f"unknown workspace_kind: {kind}")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _set_task_column(conn: sqlite3.Connection, task_id: str, column: str, value: str) -> None:
    with _kb.write_txn(conn):
        conn.execute(f"UPDATE tasks SET {column} = ? WHERE id = ?", (value, task_id))


def set_workspace_path(conn: sqlite3.Connection, task_id: str, path: Path | str) -> None:
    _set_task_column(conn, task_id, "workspace_path", str(path))


def set_branch_name(conn: sqlite3.Connection, task_id: str, branch_name: str) -> None:
    _set_task_column(conn, task_id, "branch_name", str(branch_name))


# Late-bound origin namespace (see module docstring); imported LAST so this
# module is fully populated before ``kanban_db`` imports from it.
from hermes_cli import kanban_db as _kb
