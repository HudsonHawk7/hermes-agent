"""The drive-root guard names a new top-level folder without creating one."""
from __future__ import annotations

from tests.drive_root_guard import new_top_level_dirs


def test_new_top_level_dir_is_named_by_drive():
    before = {"C:\\": frozenset({"Windows", "Users"})}
    after = {"C:\\": frozenset({"Windows", "Users", "nope"})}
    assert new_top_level_dirs(before, after) == ("C:\\nope",)


def test_preexisting_and_unlistable_drives_are_not_new_folders():
    before = {"C:\\": frozenset({"Windows"})}
    after = {
        "C:\\": frozenset({"Windows"}),
        "S:\\": frozenset({"srv"}),  # drive was not in the start snapshot
    }
    assert new_top_level_dirs(before, after) == ()


def test_several_new_folders_are_sorted():
    before = {"S:\\": frozenset()}
    after = {"S:\\": frozenset({"srv", "dev", "nope"})}
    assert new_top_level_dirs(before, after) == ("S:\\dev", "S:\\nope", "S:\\srv")
