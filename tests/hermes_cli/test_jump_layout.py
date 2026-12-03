"""Where the builds live: a tree of builds (``build_slot_a``/``build_slot_b`` + ``current``) instead of
``<home>\\slots\\A|B``, while the settings home stays exactly where it is (GM 12/3: exact paths)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from jump_support import SHA_A, SHA_B, FakeIO, fake_layout, mark_prepared

from hermes_cli import jump
from hermes_cli import jump_io


@pytest.fixture
def layout(tmp_path):
    return fake_layout(tmp_path)


def tree(tmp_path: Path, *, slots: bool = True) -> Path:
    root = tmp_path / "HyperDrive_GM"
    root.mkdir()
    if slots:
        (root / "build_slot_a").mkdir()
        (root / "build_slot_b").mkdir()
    return root


# --- the layout itself ----------------------------------------------------------------------

def test_a_home_with_nothing_recorded_keeps_todays_layout(tmp_path):
    layout = jump.Layout(tmp_path / "home")
    assert layout.slot_path("A") == tmp_path / "home" / "slots" / "A"
    assert layout.junction == tmp_path / "home" / "hermes-agent"


def test_the_tree_naming_is_build_slot_a_build_slot_b_and_current(tmp_path):
    layout = jump.tree_layout(tmp_path / "home", tmp_path / "HyperDrive_GM")
    assert layout.slot_path("A") == tmp_path / "HyperDrive_GM" / "build_slot_a"
    assert layout.slot_path("B") == tmp_path / "HyperDrive_GM" / "build_slot_b"
    assert layout.junction == tmp_path / "HyperDrive_GM" / "current"


def test_state_names_the_slots_and_wins_over_the_config_seed(tmp_path):
    home = tmp_path / "home"
    layout = fake_layout(tmp_path)
    state = jump.load_state(layout)
    state["slots"]["A"]["path"] = r"C:\HyperDrive_GM\build_slot_a"
    state["slots"]["B"]["path"] = r"C:\HyperDrive_GM\build_slot_b"
    state["junction"] = r"C:\HyperDrive_GM\current"
    jump.save_state(layout, state)
    (home / "slots" / "jump-config.json").write_text(
        json.dumps({"layout": {"slots": {"A": r"D:\other\a"}, "junction": r"D:\other\current"}}), encoding="utf-8")

    read = jump.Layout.for_home(home)
    assert read.slot_path("A") == Path(r"C:\HyperDrive_GM\build_slot_a")
    assert read.junction == Path(r"C:\HyperDrive_GM\current")


def test_the_config_seeds_a_layout_when_state_has_no_paths(tmp_path):
    home = tmp_path / "home"
    fake_layout(tmp_path)
    (home / "slots" / "jump-config.json").write_text(json.dumps({"layout": {
        "slots": {"A": str(tmp_path / "tree" / "build_slot_a"), "B": str(tmp_path / "tree" / "build_slot_b")},
        "junction": str(tmp_path / "tree" / "current")}}), encoding="utf-8")

    read = jump.Layout.for_home(home)
    assert read.slot_path("B") == tmp_path / "tree" / "build_slot_b"
    assert read.junction == tmp_path / "tree" / "current"


def test_a_state_written_before_this_change_learns_its_paths_back_filled(layout):
    state = jump.load_state(layout)
    assert state["junction"] == str(layout.junction)
    assert state["slots"]["A"]["path"] == str(layout.slot_path("A"))


def test_a_new_state_carries_the_layouts_paths(tmp_path):
    layout = jump.tree_layout(tmp_path / "home", tmp_path / "tree")
    state = jump.new_state("A", active_sha=SHA_A, now="t", layout=layout)
    assert state["junction"] == str(tmp_path / "tree" / "current")
    assert state["slots"]["B"]["path"] == str(tmp_path / "tree" / "build_slot_b")


# --- plan / apply ---------------------------------------------------------------------------

def test_the_plan_names_both_slots_and_the_link(tmp_path):
    layout = fake_layout(tmp_path)
    root = tree(tmp_path)
    outcome = jump.plan_layout(FakeIO(layout), layout, tree=root)
    assert outcome.exit_code == jump.EXIT_OK
    text = "\n".join([outcome.summary, *outcome.notes])
    assert str(root / "build_slot_a") in text and str(root / "current") in text


def test_a_tree_missing_a_build_slot_is_refused(tmp_path):
    layout = fake_layout(tmp_path)
    outcome = jump.plan_layout(FakeIO(layout), layout, tree=tree(tmp_path, slots=False))
    assert outcome.exit_code == jump.EXIT_REFUSED
    assert "build_slot_a" in outcome.summary


def test_a_real_folder_named_current_is_refused(tmp_path):
    root = tree(tmp_path)
    (root / "current").mkdir()
    layout = fake_layout(tmp_path)
    with pytest.raises(jump.JumpRefused, match="real folder"):
        jump.run_layout(FakeIO(layout), layout, tree=root, cutover=True)


def test_apply_records_the_tree_and_leaves_running_state_alone(tmp_path):
    layout = fake_layout(tmp_path)
    mark_prepared(layout, "A", SHA_A)
    before = jump.load_state(layout)
    root = tree(tmp_path)

    outcome = jump.run_layout(FakeIO(layout), layout, tree=root, cutover=False)

    assert outcome.exit_code == jump.EXIT_OK
    recorded = json.loads((layout.config_path).read_text(encoding="utf-8"))["layout"]
    assert recorded == {"slots": {"A": str(root / "build_slot_a"), "B": str(root / "build_slot_b")},
                        "junction": str(root / "current")}
    assert jump.load_state(layout) == before, "an --apply must not move the running install"
    assert not (root / "current").exists(), "the tree's link is made at cutover"


def test_cutover_refuses_while_the_gateway_runs(tmp_path):
    layout = fake_layout(tmp_path)
    io = FakeIO(layout)
    io.gateway_up = True
    with pytest.raises(jump.JumpRefused, match="still running"):
        jump.run_layout(io, layout, tree=tree(tmp_path), cutover=True)


def test_cutover_refuses_a_slot_that_is_not_a_checkout_at_the_live_sha(tmp_path):
    layout = fake_layout(tmp_path)
    mark_prepared(layout, "A", SHA_A)
    io = FakeIO(layout)
    io.gateway_up = io.desktop_up = False
    io.heads["build_slot_a"] = SHA_B
    with pytest.raises(jump.JumpRefused, match="prepare it first"):
        jump.run_layout(io, layout, tree=tree(tmp_path), cutover=True)


def test_cutover_points_the_home_link_at_current_and_records_the_paths(tmp_path):
    home = tmp_path / "home"
    layout = fake_layout(tmp_path)
    mark_prepared(layout, "A", SHA_A)
    (layout.slots_root / "A").mkdir()
    root = tree(tmp_path)
    io = FakeIO(layout)
    io.gateway_up = io.desktop_up = False
    io.heads["build_slot_a"] = SHA_A

    outcome = jump.run_layout(io, layout, tree=root, cutover=True)

    assert outcome.exit_code == jump.EXIT_OK, outcome
    assert (root / "current").is_dir() and jump.is_link(root / "current")
    # The home link points at the tree's ``current``, which is what switch-slot flips.
    assert io.names().count("repoint") == 1 and io.link == "current"
    state = jump.load_state(jump.Layout(home))
    assert state["junction"] == str(root / "current")
    assert state["slots"]["A"]["path"] == str(root / "build_slot_a")
    # The old real folders are named and left; nothing is deleted through a link.
    assert (layout.slots_root / "A").is_dir()
    assert any("left" in note for note in outcome.notes)


# --- the desktop step -----------------------------------------------------------------------

def test_a_tree_slot_builds_its_own_sealed_python_with_the_bundled_recipe(tmp_path, monkeypatch):
    layout = jump.tree_layout(tmp_path / "home", tmp_path / "tree")
    io = jump_io.RealJumpIO(layout, run=_no_run)
    monkeypatch.setattr(io, "slot_python", lambda slot: Path("/slot/python"))
    (argv, _cwd), = io.commands("desktop", "A", SHA_A)
    assert Path(argv[1]).name == "desktop.py"
    assert "--variant" in argv and argv[argv.index("--variant") + 1] == "bundled"
    assert SHA_A in argv
    env = io.command_env("desktop", "A", SHA_A)
    assert env["HERMES_DESKTOP_VARIANT"] == "bundled"
    # Settings stay in the one home; the app is pointed at it at build time (forward slashes: JSON).
    assert json.loads(env["HERMES_BUNDLE_ENV_JSON"]) == {
        "HERMES_DESKTOP_USER_DATA_DIR": (tmp_path / "home").as_posix()}


def test_a_plain_home_keeps_the_in_place_desktop_build(tmp_path, monkeypatch):
    layout = jump.Layout(tmp_path / "home")
    io = jump_io.RealJumpIO(layout, run=_no_run)
    monkeypatch.setattr(io, "slot_python", lambda slot: Path("/slot/python"))
    (argv, _cwd), = io.commands("desktop", "A", SHA_A)
    assert "-c" in argv and "bundled" not in " ".join(argv)
    assert io.command_env("desktop", "A", SHA_A) == {}


def _no_run(argv, cwd=None, env=None):
    raise AssertionError(f"no command may run here: {argv}")
