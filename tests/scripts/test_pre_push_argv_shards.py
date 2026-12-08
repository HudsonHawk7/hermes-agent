"""Unit tests for the pre-push argv sharding (WinError 206 on a catch-up merge)."""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import pre_push


def test_short_command_is_not_sharded():
    argv = ("ruff", "check", "a.py", "b.py")
    assert pre_push._shard_argv(argv) == [argv]


def test_oversized_file_list_is_sharded_under_the_limit():
    files = tuple(f"agent/some/deep/package/module_{index:04d}.py" for index in range(2000))
    argv = ("ruff", "check", *files)

    shards = pre_push._shard_argv(argv)

    assert len(shards) > 1
    for shard in shards:
        assert pre_push._argv_char_len(shard) <= pre_push._ARGV_CHAR_LIMIT
        assert shard[:2] == argv[:2]
    assert [part for shard in shards for part in shard[2:]] == list(files)


def test_flag_only_oversized_command_is_left_alone():
    argv = ("tool", "--" + "x" * 40_000)
    assert pre_push._shard_argv(argv) == [argv]
