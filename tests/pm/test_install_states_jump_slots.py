"""A jump slot's standby environment survives retention (``pm/install_states.py``).

Every jump slot (``<home>/slots/A``, ``<home>/slots/B``) is a full checkout with its own install
state under ``<home>/installs/<key>``.  ``live_install_state_names`` only knew the running
gateway's checkout and the ``<home>/hermes-agent`` sibling, so a full install started from any
other worktree pruned the standby slot's environment (12/3 03:34: slot A's state, key
``2a1b75eb66db9903``, removed) and ``hermes jump back`` refused because the slot was not ready.

A state dir reachable through a junction under ``installs/`` is the same hazard from the other
side: ``Path.is_symlink()`` is False for a junction, so ``shutil.rmtree`` walked into the link
and emptied the real state dir behind it.  Only the directory entry may go.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import pm.environments
import pm.install_states
from pm.environments import install_key
from pm.install_states import (
    collect_orphan_install_states,
    live_install_state_names,
    prune_install_states,
)


def _state(installs: Path, key: str, project_root: Path) -> Path:
    """An install state dir shaped like a real one: it records the checkout it belongs to."""
    state = installs / key
    (state / "inputs").mkdir(parents=True)
    (state / "inputs" / ".project-root").write_text(str(project_root), encoding="utf-8")
    (state / "environments" / "gen" / "venv").mkdir(parents=True)
    return state


def _checkout(path: Path) -> Path:
    """A checkout: ``hermes_cli`` is what marks a directory as an install root."""
    (path / "hermes_cli").mkdir(parents=True, exist_ok=True)
    (path / "hermes_cli" / "__init__.py").write_text("", encoding="utf-8")
    return path


def _home_with_slots(tmp_path: Path) -> tuple[Path, Path]:
    home = tmp_path / "home"
    (home / "installs").mkdir(parents=True)
    return home, home / "installs"


def _junction(target: Path, link: Path) -> None:
    import _winapi

    link.parent.mkdir(parents=True, exist_ok=True)
    _winapi.CreateJunction(str(target), str(link))


def _link_dir(target: Path, link: Path) -> None:
    """A directory link the way each host makes one without privilege: junction or symlink."""
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        _junction(target, link)
    else:
        link.symlink_to(target, target_is_directory=True)


def test_a_home_without_slots_adds_no_key_and_prunes_as_before(tmp_path):
    """Negative case first: no ``slots/`` means no slot key invented, and nothing else changes."""
    home, installs = _home_with_slots(tmp_path)
    sibling = _checkout(home / "hermes-agent")
    sibling_state = _state(installs, install_key(sibling), sibling)
    other = _state(installs, "otherkey00000001", tmp_path / "wt-other")

    assert live_install_state_names(installs) == {install_key(sibling)}

    removed = prune_install_states(installs, keep_newest=0)
    assert sibling_state.is_dir()
    assert not other.exists()
    assert [p.name for p in removed] == ["otherkey00000001"]


def test_a_slot_that_is_not_a_checkout_adds_no_key(tmp_path):
    """An empty ``slots/A`` is not an install: keep the key only for a real slot checkout."""
    home, installs = _home_with_slots(tmp_path)
    sibling = _checkout(home / "hermes-agent")
    _state(installs, install_key(sibling), sibling)
    (home / "slots" / "A").mkdir(parents=True)

    assert live_install_state_names(installs) == {install_key(sibling)}


def test_every_jump_slot_state_is_live_and_survives_prune(tmp_path):
    """The standby slot's environment is a live install: a retention pass must not delete it."""
    home, installs = _home_with_slots(tmp_path)
    slot_a = _checkout(home / "slots" / "A")
    slot_b = _checkout(home / "slots" / "B")
    sibling = _checkout(home / "hermes-agent")
    a_state = _state(installs, install_key(slot_a), slot_a)
    b_state = _state(installs, install_key(slot_b), slot_b)
    sibling_state = _state(installs, install_key(sibling), sibling)
    stale = _state(installs, "stalekey00000001", tmp_path / "wt-gone")

    names = live_install_state_names(installs)
    assert {install_key(slot_a), install_key(slot_b)} <= names

    # keep_newest=0: nothing outside the live set survives, so the slots survive on identity alone.
    removed = prune_install_states(installs, keep_newest=0)
    assert a_state.is_dir(), "slot A's environment must survive a retention pass"
    assert b_state.is_dir(), "slot B's environment must survive a retention pass"
    assert sibling_state.is_dir()
    assert not stale.exists()
    assert [p.name for p in removed] == ["stalekey00000001"]


@pytest.mark.platforms("windows")
def test_a_kept_junction_entry_keeps_the_state_dir_behind_it(tmp_path):
    """A kept ``installs/<key>`` junction: the real state dir behind it is never a candidate."""
    home, installs = _home_with_slots(tmp_path)
    slot_b = _checkout(home / "slots" / "B")
    _checkout(home / "hermes-agent")
    target = tmp_path / "bigdisk" / "state-behind-the-link"
    (target / "environments" / "gen" / "venv").mkdir(parents=True)
    (target / "inputs").mkdir()
    (target / "inputs" / ".project-root").write_text(str(slot_b), encoding="utf-8")
    link = installs / install_key(slot_b)
    _junction(target, link)

    names = live_install_state_names(installs)
    assert link.name in names
    assert target.name in names, "the real state dir behind a kept junction is kept by name too"

    removed = prune_install_states(installs, keep_newest=0)
    assert os.path.lexists(link), "a kept junction entry stays"
    assert (target / "environments" / "gen" / "venv").is_dir()
    assert removed == []


@pytest.mark.platforms("windows")
def test_an_unkept_junction_loses_only_its_link(tmp_path):
    """Retention removes the junction, never the target; a plain state dir is still removed whole."""
    home, installs = _home_with_slots(tmp_path)
    _checkout(home / "hermes-agent")
    _checkout(home / "slots" / "A")
    target = tmp_path / "bigdisk" / "oldstate-behind-the-link"
    (target / "environments" / "gen" / "venv").mkdir(parents=True)
    (target / "inputs").mkdir()
    # Checkout outside the data root and not under a .worktrees/ dir: not provably deleted, so the
    # orphan pass leaves it and the retention pass is what decides.
    (target / "inputs" / ".project-root").write_text(str(tmp_path / "review" / "gone"), encoding="utf-8")
    link = installs / "linkkey000000001"
    _junction(target, link)
    real = _state(installs, "realkey00000002", tmp_path / "review" / "gone-too")

    removed = prune_install_states(installs, keep_newest=0)
    assert not os.path.lexists(link), "the junction entry itself goes"
    assert (target / "environments" / "gen" / "venv").is_dir(), "its target is untouched"
    assert (target / "inputs" / ".project-root").is_file()
    assert not real.exists(), "twin: a plain state dir outside the keep set is removed whole"
    assert sorted(p.name for p in removed) == ["linkkey000000001", "realkey00000002"]


@pytest.mark.platforms("windows")
def test_an_orphan_junction_is_unlinked_not_emptied_through(tmp_path):
    """The orphan pass, too: a link whose checkout is provably deleted loses the link only."""
    home, installs = _home_with_slots(tmp_path)
    _checkout(home / "hermes-agent")
    _checkout(home / "slots" / "A")
    target = tmp_path / "bigdisk" / "orphan-behind-the-link"
    (target / "environments" / "gen" / "venv").mkdir(parents=True)
    (target / "inputs").mkdir()
    # Under the data root and gone: provably deleted, so the orphan pass picks this entry up.
    (target / "inputs" / ".project-root").write_text(str(home / "scratch-clone"), encoding="utf-8")
    link = installs / "orphanlink000001"
    _junction(target, link)

    removed = collect_orphan_install_states(installs)
    assert [p.name for p in removed] == ["orphanlink000001"]
    assert not os.path.lexists(link)
    assert (target / "environments" / "gen" / "venv").is_dir()
    assert (target / "inputs" / ".project-root").is_file()


def test_a_slot_state_dir_kept_under_an_old_checkout_key_is_kept(tmp_path):
    """``jump adopt`` turns the live ``hermes-agent`` checkout into ``slots/A``; its state dir keeps
    the key of the path it was created under. The slot's own key alone would leave it unkept, so a
    state dir whose record names a slot checkout is kept by name too (12/3 03:34: slot A lost its
    environment this way)."""
    home, installs = _home_with_slots(tmp_path)
    slot_a = _checkout(home / "slots" / "A")
    slot_b = _checkout(home / "slots" / "B")
    _link_dir(slot_b, home / "hermes-agent")  # jump: hermes-agent is a link to the active slot
    adopted = _state(installs, "oldadoptkey00001", slot_a)  # key of a path that is no longer a slot

    names = live_install_state_names(installs)
    assert adopted.name in names, "a state dir recorded against a slot checkout is live"
    assert install_key(slot_a) in names  # the slot's own key, for state rebuilt there
    assert install_key(slot_b) in names

    removed = prune_install_states(installs, keep_newest=0)
    assert adopted.is_dir(), "slot A's environment must survive even under its pre-adoption key"
    assert removed == []
