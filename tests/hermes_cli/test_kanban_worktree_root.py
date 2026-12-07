"""Card worktrees land under ``kanban.worktree_root`` and are reaped when the card ends.

Defect (2026-12-05): project-linked and repo-anchored kanban cards materialised
their worktree at ``<repo>/.worktrees/<task-id>`` — inside the C: primary
checkout — and completion preserved them forever, because an agent's untracked
build output counted as "work" (``_worktree_is_dirty``). Five such trees
(835 MB, idle 67-199 h, code long merged) had to be removed by hand.

Behaviour contract:
  * ``kanban.worktree_root`` set  -> ``<root>/<repo-slug>/<task-id>``;
    unset (NULL) -> today's ``<repo>/.worktrees/<task-id>`` (no hidden default).
  * A finished card's worktree is removed when the only local state is
    untracked output; tracked edits and unpushed commits always win a reprieve,
    and the reprieve is recorded on the card.
  * ``hermes kanban gc`` sweeps the root for trees whose card is gone.
  * Boards share one root: a sweep on one board never reaps a tree another
    board's card still owns (the folder name carries no board), and a tree
    shared by a live card is kept.

Real local git repos only — no network, no git mocks.
"""

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_workspace as kbw


def _git(args, cwd):
    return subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", check=False,
    )


def _commit(repo, name: str, text: str) -> None:
    (repo / name).write_text(text)
    _git(["add", name], repo)
    _git(["commit", "-m", f"add {name}"], repo)


@pytest.fixture
def repo(tmp_path):
    """A real repo (named like a Force checkout) whose origin is a bare sibling."""
    bare = tmp_path / "origin.git"
    bare.mkdir()
    _git(["init", "--bare", "--initial-branch=main"], bare)
    r = tmp_path / "Force_2.1"
    r.mkdir()
    _git(["init", "--initial-branch=main"], r)
    _git(["config", "user.email", "test@test.com"], r)
    _git(["config", "user.name", "Test"], r)
    _commit(r, "README.md", "# repo\n")
    _git(["remote", "add", "origin", str(bare)], r)
    _git(["push", "-u", "origin", "main"], r)
    _git(["fetch", "origin"], r)
    return r


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    return tmp_path


def _set_root(monkeypatch, root):
    import hermes_cli.config as cfg

    value = None if root is None else str(root)
    monkeypatch.setattr(cfg, "load_config_readonly", lambda: {"kanban": {"worktree_root": value}})


def _task(task_id="t_abc123", repo=None, branch="hera/2.1/fix", path=None):
    return SimpleNamespace(
        id=task_id, branch_name=branch,
        workspace_path=str(path if path is not None else repo),
    )


def _worktree_list(repo) -> str:
    return _git(["worktree", "list", "--porcelain"], repo).stdout


# --------------------------------------------------------------------------
# The setting: explicit, absolute, NULL = off
# --------------------------------------------------------------------------

def test_worktree_root_unset_means_off(monkeypatch):
    _set_root(monkeypatch, None)
    assert kbw.configured_worktree_root() is None


def test_worktree_root_blank_means_off(monkeypatch):
    import hermes_cli.config as cfg

    monkeypatch.setattr(cfg, "load_config_readonly", lambda: {"kanban": {"worktree_root": "  "}})
    assert kbw.configured_worktree_root() is None


def test_worktree_root_relative_is_refused(monkeypatch):
    _set_root(monkeypatch, "relative/worktrees")
    assert kbw.configured_worktree_root() is None


def test_worktree_root_absolute_is_honoured(monkeypatch, tmp_path):
    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    assert kbw.configured_worktree_root() == root


# --- the same three answers, through the real config file (no monkeypatched loader) ---

@pytest.fixture
def config_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes-config"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return home


def _write_config(home, body: str) -> None:
    (home / "config.yaml").write_text(body, encoding="utf-8")


def test_configured_root_round_trips_from_the_config_file(config_home, tmp_path):
    root = tmp_path / "wtroot"
    _write_config(config_home, f"kanban:\n  worktree_root: {root.as_posix()}\n")
    assert kbw.configured_worktree_root() == root


def test_relative_root_is_refused_from_the_config_file(config_home):
    _write_config(config_home, "kanban:\n  worktree_root: rel/at/ive\n")
    assert kbw.configured_worktree_root() is None


def test_null_root_in_the_config_file_means_off(config_home):
    _write_config(config_home, "kanban:\n  worktree_root:\n")
    assert kbw.configured_worktree_root() is None


# --------------------------------------------------------------------------
# AC 1: the card's worktree is created under the configured root, not on C:
# --------------------------------------------------------------------------

def test_repo_anchored_card_lands_under_the_root(repo, tmp_path, monkeypatch):
    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    path, branch = kbw._resolve_worktree_workspace(_task(repo=repo))
    assert Path(path) == root / repo.name / "t_abc123"
    assert Path(path).is_dir()
    assert branch == "hera/2.1/fix"
    assert not (repo / ".worktrees").exists()


def test_repo_anchored_card_keeps_the_old_layout_when_the_root_is_off(repo, monkeypatch):
    _set_root(monkeypatch, None)
    path, _ = kbw._resolve_worktree_workspace(_task(repo=repo))
    assert Path(path) == repo / ".worktrees" / "t_abc123"


def test_child_of_an_off_repo_worktree_keeps_its_project(repo, tmp_path, monkeypatch):
    """A child card filed from a tree under the root still learns its repo.

    ``<repo>/.worktrees/<id>`` gave the repo away by position; a tree under the root
    does not, so the link is read from the worktree's git metadata instead.
    """
    from hermes_cli import kanban_db_project_link as link

    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    source = root / repo.name / "t_parent01"
    assert _git(["worktree", "add", "-b", "wt/t_parent01", str(source)], repo).returncode == 0

    class _Pdb:
        Project = SimpleNamespace

        @staticmethod
        def normalize_slug(value):
            return value

    source_task = SimpleNamespace(
        id="t_parent01", project_id="proj-1", workspace_kind="worktree",
        workspace_path=str(source), branch_name="wt/t_parent01",
    )
    project, project_repo = link.project_from_source_task(
        source_task, _Pdb, "proj-1", "worktree", None,
    )
    assert project_repo == str(repo)
    assert project.primary_path == str(repo)


def test_project_linked_card_records_its_path_under_the_root(board, repo, tmp_path, monkeypatch):
    from hermes_cli import projects_db as pdb

    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    with pdb.connect_closing() as pconn:
        project_id = pdb.create_project(pconn, name="force", primary_path=str(repo))
    with kbc.connect_closing() as conn:
        tid = kb.create_task(conn, title="linked", project_id=project_id, workspace_kind="worktree")
        row = conn.execute("SELECT workspace_path FROM tasks WHERE id=?", (tid,)).fetchone()
    assert Path(row["workspace_path"]) == root / repo.name / tid
    assert not (repo / ".worktrees").exists()


# --------------------------------------------------------------------------
# AC 2: a finished card leaves no worktree behind
# --------------------------------------------------------------------------

def test_untracked_output_does_not_pin_a_finished_worktree(repo, tmp_path, monkeypatch):
    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    path, _ = kbw._resolve_worktree_workspace(_task(task_id="t_done001", repo=repo, branch="wt/t_done001"))
    (Path(path) / "build.out").write_text("artifact\n")
    kbw._cleanup_worktree_workspace("t_done001", str(path), "wt/t_done001")
    assert not Path(path).exists(), "untracked build output must not pin the worktree"
    assert "t_done001" not in _worktree_list(repo)


def test_tracked_edit_still_pins_a_finished_worktree(repo, tmp_path, monkeypatch):
    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    path, _ = kbw._resolve_worktree_workspace(_task(task_id="t_done002", repo=repo, branch="wt/t_done002"))
    (Path(path) / "README.md").write_text("edited, uncommitted\n")
    kbw._cleanup_worktree_workspace("t_done002", str(path), "wt/t_done002")
    assert Path(path).is_dir(), "uncommitted tracked edits must never be deleted"


def test_unpushed_commit_still_pins_a_finished_worktree(repo, tmp_path, monkeypatch):
    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    path, _ = kbw._resolve_worktree_workspace(_task(task_id="t_done003", repo=repo, branch="wt/t_done003"))
    _commit(Path(path), "work.txt", "unpushed\n")
    kbw._cleanup_worktree_workspace("t_done003", str(path), "wt/t_done003")
    assert Path(path).is_dir(), "unpushed commits must never be deleted"


def test_preserved_worktree_says_why_on_the_board(board, repo, tmp_path, monkeypatch):
    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    with kbc.connect_closing() as conn:
        tid = kb.create_task(conn, title="stuck tree")
        path, _ = kbw._resolve_worktree_workspace(_task(task_id=tid, repo=repo, branch=f"wt/{tid}"))
        with kb.write_txn(conn):
            conn.execute(
                "UPDATE tasks SET workspace_kind='worktree', branch_name=?, workspace_path=? WHERE id=?",
                (f"wt/{tid}", str(path), tid),
            )
        (Path(path) / "README.md").write_text("edited\n")
        kbw._cleanup_worktree_workspace(tid, str(path), f"wt/{tid}", conn=conn)
        kinds = {r["kind"] for r in conn.execute("SELECT kind FROM task_events WHERE task_id=?", (tid,))}
    assert Path(path).is_dir()
    assert "workspace_worktree_kept" in kinds


# --------------------------------------------------------------------------
# Orphans: a worktree whose card row is gone must not linger under the root
# --------------------------------------------------------------------------

def test_gc_sweep_reaps_an_orphaned_tree_under_the_root(board, repo, tmp_path, monkeypatch):
    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    path, _ = kbw._resolve_worktree_workspace(_task(task_id="t_gone001", repo=repo, branch="wt/t_gone001"))
    (Path(path) / "leftover.out").write_text("junk\n")
    with kbc.connect_closing() as conn:
        removed = kbw.sweep_worktree_root(conn)
    assert removed == 1
    assert not Path(path).exists()


def test_gc_sweep_keeps_a_live_cards_tree(board, repo, tmp_path, monkeypatch):
    root = tmp_path / "wtroot"
    _set_root(monkeypatch, root)
    with kbc.connect_closing() as conn:
        tid = kb.create_task(conn, title="still running")
        path, _ = kbw._resolve_worktree_workspace(_task(task_id=tid, repo=repo, branch=f"wt/{tid}"))
        with kb.write_txn(conn):
            conn.execute(
                "UPDATE tasks SET workspace_kind='worktree', branch_name=?, workspace_path=? WHERE id=?",
                (f"wt/{tid}", str(path), tid),
            )
        removed = kbw.sweep_worktree_root(conn)
    assert removed == 0
    assert Path(path).is_dir()


# --------------------------------------------------------------------------
# Boards share one root: gc on one board must not reap another board's tree
# --------------------------------------------------------------------------

def _card_with_tree(conn, repo, *, title, board=None):
    """A live card whose worktree is materialised under the configured root."""
    tid = kb.create_task(conn, title=title)
    path, branch = kbw._resolve_worktree_workspace(
        _task(task_id=tid, repo=repo, branch=f"wt/{tid}"), board=board
    )
    with kb.write_txn(conn):
        conn.execute(
            "UPDATE tasks SET workspace_kind='worktree', branch_name=?, workspace_path=? WHERE id=?",
            (branch, str(path), tid),
        )
    return tid, Path(path)


@pytest.fixture
def two_boards(board):
    kb.create_board("alpha")
    kb.create_board("beta")
    return board


def test_card_tree_records_its_board_beside_the_checkout(board, repo, tmp_path, monkeypatch):
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing() as conn:
        _tid, path = _card_with_tree(conn, repo, title="owner named", board=kb.get_current_board())
    marker = path.parent / (path.name + ".board")
    assert marker.read_text(encoding="utf-8").strip() == kb.get_current_board()


def test_gc_on_another_board_keeps_a_live_cards_tree(two_boards, repo, tmp_path, monkeypatch):
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing(board="alpha") as conn_a:
        tid, path = _card_with_tree(conn_a, repo, title="live on alpha", board="alpha")
    (path / "build.out").write_text("in-flight build output\n")
    with kbc.connect_closing(board="beta") as conn_b:
        removed = kbw.sweep_worktree_root(conn_b)
    assert removed == 0, "gc on board beta reaped a live card's tree owned by board alpha"
    assert path.is_dir()
    assert tid in _worktree_list(repo)


def test_gc_reaps_its_own_orphan_and_keeps_the_other_boards_live_tree(
    two_boards, repo, tmp_path, monkeypatch
):
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing(board="beta") as conn_b:
        _, live_path = _card_with_tree(conn_b, repo, title="live on beta", board="beta")
    with kbc.connect_closing(board="alpha") as conn_a:
        gone_id, gone_path = _card_with_tree(conn_a, repo, title="row will vanish", board="alpha")
        with kb.write_txn(conn_a):
            conn_a.execute("DELETE FROM tasks WHERE id=?", (gone_id,))
    (live_path / "build.out").write_text("in-flight build output\n")
    with kbc.connect_closing(board="alpha") as conn_a:
        removed = kbw.sweep_worktree_root(conn_a)
    assert removed == 1, "its own orphan must still be reaped (and only that one)"
    assert not gone_path.exists()
    assert live_path.is_dir(), "board beta's live tree must survive gc on board alpha"


def test_gc_honours_the_board_marker_even_with_no_row_on_this_board(
    two_boards, repo, tmp_path, monkeypatch
):
    """The marker speaks for the tree when the other board's rows are not here.

    Covers the case the row scan cannot: board beta's database unreadable or
    gone. A tree that says beta is never this board's orphan.
    """
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing(board="alpha") as conn_a:
        gone_id, path = _card_with_tree(conn_a, repo, title="handed to beta", board="alpha")
        with kb.write_txn(conn_a):
            conn_a.execute("DELETE FROM tasks WHERE id=?", (gone_id,))
    kbw.write_worktree_board_marker(path, "beta")
    with kbc.connect_closing(board="alpha") as conn_a:
        removed = kbw.sweep_worktree_root(conn_a)
    assert removed == 0
    assert path.is_dir()


def test_gc_keeps_a_markerless_tree_a_live_card_on_another_board_points_at(
    two_boards, repo, tmp_path, monkeypatch
):
    """A tree materialised before the marker existed is judged by the sibling boards."""
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing(board="beta") as conn_b:
        _tid, path = _card_with_tree(conn_b, repo, title="live on beta", board="beta")
    (path.parent / (path.name + ".board")).unlink()  # pre-marker tree
    with kbc.connect_closing(board="alpha") as conn_a:
        removed = kbw.sweep_worktree_root(conn_a)
    assert removed == 0, "board alpha reaped a tree with no marker that board beta still owns"
    assert path.is_dir()


def test_removing_a_card_tree_removes_its_board_marker(board, repo, tmp_path, monkeypatch):
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing() as conn:
        tid, path = _card_with_tree(conn, repo, title="marker dies with its tree",
                                    board=kb.get_current_board())
        marker = path.parent / (path.name + ".board")
        assert marker.is_file()
        assert kbw._cleanup_worktree_workspace(tid, str(path), f"wt/{tid}", conn=conn) is True
    assert not path.exists()
    assert not marker.exists(), "a marker outliving its tree keeps an orphan looking owned"


def test_redispatch_adopts_a_tree_that_has_no_board_marker(board, repo, tmp_path, monkeypatch):
    """A tree materialised before the marker existed is claimed by the next dispatch."""
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing() as conn:
        tid, path = _card_with_tree(conn, repo, title="adopt me", board=kb.get_current_board())
    marker = path.parent / (path.name + ".board")
    marker.unlink()
    with kbc.connect_closing() as conn:
        again, _branch = kbw._resolve_worktree_workspace(
            _task(task_id=tid, repo=repo, branch=f"wt/{tid}"), board=kb.get_current_board()
        )
    assert Path(again) == path
    assert marker.read_text(encoding="utf-8").strip() == kb.get_current_board()


def _waiting_card(conn, folder: Path, *, title: str) -> tuple[str, Path]:
    """A live card created for a project: it has a path and ``.repo-path``, no tree yet."""
    tid = kb.create_task(conn, title=title)
    path = folder / tid
    with kb.write_txn(conn):
        conn.execute(
            "UPDATE tasks SET workspace_kind='worktree', workspace_path=? WHERE id=?",
            (str(path), tid),
        )
    return tid, path


def test_prune_clears_the_ghost_marker_and_prunes_a_folder_no_live_card_needs(
    board, repo, tmp_path, monkeypatch
):
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing() as conn:
        tid, path = _card_with_tree(conn, repo, title="orphan", board=kb.get_current_board())
        slug_dir = path.parent
        (slug_dir / "t_stale.board").write_text("ghost\n", encoding="utf-8")
        with kb.write_txn(conn):
            conn.execute("DELETE FROM tasks WHERE id=?", (tid,))
        assert kbw._cleanup_worktree_workspace(tid, str(path), f"wt/{tid}", conn=conn) is True
    assert not path.exists()
    assert not slug_dir.exists(), "a slug folder no live card needs is still pruned"


def test_prune_keeps_the_folder_a_waiting_card_still_needs(board, repo, tmp_path, monkeypatch):
    """``create_task`` records the path and ``.repo-path`` before the tree exists.

    A sibling's completion used to unlink the marker and the folder, so the
    waiting card's dispatch could not find the repo to rebuild its tree.
    """
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing() as conn:
        done_tid, path = _card_with_tree(conn, repo, title="finishes first", board=kb.get_current_board())
        slug_dir = path.parent
        _waiting_card(conn, slug_dir, title="waiting on parents")
        with kb.write_txn(conn):
            conn.execute("UPDATE tasks SET status='done' WHERE id=?", (done_tid,))
        (slug_dir / "t_stale.board").write_text("ghost\n", encoding="utf-8")
        assert kbw._cleanup_worktree_workspace(done_tid, str(path), f"wt/{done_tid}", conn=conn) is True
    assert not path.exists()
    assert not (slug_dir / "t_stale.board").exists(), "a ghost board marker is still cleared"
    assert slug_dir.is_dir(), "the folder a waiting card needs must stand"
    assert (slug_dir / ".repo-path").is_file(), "the marker a rebuild needs must stand"


def test_waiting_card_dispatches_into_the_folder_a_sibling_left_behind(
    board, repo, tmp_path, monkeypatch
):
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing() as conn:
        done_tid, path = _card_with_tree(conn, repo, title="finishes first", board=kb.get_current_board())
        waiting, waiting_path = _waiting_card(conn, path.parent, title="waiting on parents")
        with kb.write_txn(conn):
            conn.execute("UPDATE tasks SET status='done' WHERE id=?", (done_tid,))
        kbw._cleanup_worktree_workspace(done_tid, str(path), f"wt/{done_tid}", conn=conn)
        tree, branch = kbw._resolve_worktree_workspace(
            _task(task_id=waiting, branch=f"wt/{waiting}", path=waiting_path),
            board=kb.get_current_board(),
        )
    assert Path(tree) == waiting_path
    assert waiting_path.is_dir(), "dispatch must materialise the waiting card's tree"
    assert branch == f"wt/{waiting}"
    marker = waiting_path.parent / (waiting + ".board")
    assert marker.read_text(encoding="utf-8").strip() == kb.get_current_board()
    assert waiting in _worktree_list(repo)


def test_prune_never_removes_a_folder_that_still_holds_a_tree(board, repo, tmp_path, monkeypatch):
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing() as conn:
        keep_tid, keep_path = _card_with_tree(conn, repo, title="still running", board=kb.get_current_board())
        done_tid, done_path = _card_with_tree(conn, repo, title="finishes", board=kb.get_current_board())
        slug_dir = done_path.parent
        (slug_dir / "t_ghost.board").write_text("ghost\n", encoding="utf-8")
        assert kbw._cleanup_worktree_workspace(done_tid, str(done_path), f"wt/{done_tid}", conn=conn) is True
    assert not done_path.exists()
    assert keep_path.is_dir(), "a sibling card's tree is never taken with it"
    assert (slug_dir / (keep_tid + ".board")).is_file(), (
        "the live sibling's board marker still names its owner"
    )
    assert not (slug_dir / "t_ghost.board").exists(), "a ghost beside a live tree is still cleared"
    assert (slug_dir / ".repo-path").is_file()


def test_prune_keeps_the_folder_a_card_on_another_board_still_needs(
    two_boards, repo, tmp_path, monkeypatch
):
    """The claim that keeps the folder lives in the other board's row."""
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing(board="alpha") as conn_a:
        done_tid, path = _card_with_tree(conn_a, repo, title="finishes on alpha", board="alpha")
    with kbc.connect_closing(board="beta") as conn_b:
        _waiting_card(conn_b, path.parent, title="waiting on beta")
    with kbc.connect_closing(board="alpha") as conn_a:
        with kb.write_txn(conn_a):
            conn_a.execute("UPDATE tasks SET status='done' WHERE id=?", (done_tid,))
        assert kbw._cleanup_worktree_workspace(done_tid, str(path), f"wt/{done_tid}", conn=conn_a) is True
    assert not path.exists()
    assert (path.parent / ".repo-path").is_file(), "board beta's waiting card still needs the folder"


def test_prune_without_a_connection_keeps_the_folder(board, repo, tmp_path, monkeypatch):
    """No connection means the folder cannot be proven unused, so it stands."""
    _set_root(monkeypatch, tmp_path / "wtroot")
    path, _ = kbw._resolve_worktree_workspace(
        _task(task_id="t_noconn1", repo=repo, branch="wt/t_noconn1")
    )
    assert kbw._cleanup_worktree_workspace("t_noconn1", str(path), "wt/t_noconn1") is True
    assert not Path(path).exists()
    assert (Path(path).parent / ".repo-path").is_file()


def test_gc_keeps_a_tree_shared_with_a_live_card(board, repo, tmp_path, monkeypatch):
    """A child card inherits the parent's worktree path; the parent's end is not the tree's end."""
    _set_root(monkeypatch, tmp_path / "wtroot")
    with kbc.connect_closing() as conn:
        parent, path = _card_with_tree(conn, repo, title="parent", board=kb.get_current_board())
        child = kb.create_task(conn, title="child", parents=[parent])
        with kb.write_txn(conn):
            conn.execute(
                "UPDATE tasks SET workspace_kind='worktree', branch_name=?, workspace_path=? WHERE id=?",
                (f"wt/{parent}", str(path), child),
            )
            conn.execute("UPDATE tasks SET status='done' WHERE id=?", (parent,))
        removed = kbw.sweep_worktree_root(conn)
    assert removed == 0
    assert path.is_dir()

