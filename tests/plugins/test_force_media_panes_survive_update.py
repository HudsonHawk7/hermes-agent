"""Survival proof: a bundled plugin and its profile enable outlast an update.

This is the mechanism that fixes the lost-panes bug. ``hermes update`` with the
``update_in_place`` strategy merges origin/main INTO ``force/carry`` without
moving the checkout, so anything committed in the fork's tracked tree rides
through untouched. An untracked home copy never had that protection — which is
exactly why kalshi_desk / scene-builder / avatar-map were wiped on every update.

These tests build a real fork/upstream git pair, merge upstream the way the
update does, and assert the bundled plugin's files are intact and the audit
guard still reads an enabling profile as tracked (not at-risk). The contrast
test shows an untracked home copy is unprotected and gets flagged.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from hermes_cli.plugin_audit import BUNDLED, at_risk, audit


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


def _init(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")


def _write_profile(home: Path, name: str, enabled: list[str]) -> None:
    prof = home / "profiles" / name
    prof.mkdir(parents=True, exist_ok=True)
    body = "plugins:\n  enabled:\n" + "".join(f"    - {e}\n" for e in enabled)
    (prof / "config.yaml").write_text(body, encoding="utf-8")


def test_bundled_plugin_and_enable_survive_upstream_merge(tmp_path):
    upstream = tmp_path / "upstream"
    _init(upstream)
    (upstream / "core.txt").write_text("v1\n", encoding="utf-8")
    _git(upstream, "add", ".")
    _git(upstream, "commit", "-qm", "c1")

    fork = tmp_path / "fork"
    _git(tmp_path, "clone", "-q", str(upstream), str(fork))
    _git(fork, "config", "user.email", "t@example.com")
    _git(fork, "config", "user.name", "T")

    # The fork parks on force/carry and commits a bundled plugin (like our panes).
    _git(fork, "checkout", "-qb", "force/carry")
    pane = fork / "plugins" / "kalshi_desk"
    pane.mkdir(parents=True)
    (pane / "plugin.yaml").write_text("name: kalshi_desk\n", encoding="utf-8")
    (pane / "__init__.py").write_text("def register(ctx):\n    pass\n", encoding="utf-8")
    _git(fork, "add", ".")
    _git(fork, "commit", "-qm", "carry: bundle kalshi_desk")
    carried = (pane / "plugin.yaml").read_text(encoding="utf-8")

    # Upstream moves on (new file + changed file), as an update would bring.
    (upstream / "core.txt").write_text("v2\n", encoding="utf-8")
    (upstream / "new.txt").write_text("added upstream\n", encoding="utf-8")
    _git(upstream, "add", ".")
    _git(upstream, "commit", "-qm", "c2")

    # update_in_place: merge origin/main INTO force/carry; the checkout never moves.
    _git(fork, "fetch", "-q", "origin", "main")
    _git(fork, "merge", "--no-edit", "-q", "origin/main")

    # (1) the upstream change arrived AND the bundled plugin survived untouched.
    assert (fork / "new.txt").is_file()
    assert (fork / "core.txt").read_text(encoding="utf-8") == "v2\n"
    assert (pane / "plugin.yaml").read_text(encoding="utf-8") == carried
    assert (pane / "__init__.py").is_file()

    # (2) a profile that enables it still resolves it as tracked, not at-risk.
    home = tmp_path / "home"
    _write_profile(home, "grandmaster", ["kalshi_desk"])
    rows = audit(home, fork / "plugins")
    assert [r.status for r in rows] == [BUNDLED]
    assert at_risk(rows) == []


def test_untracked_home_plugin_is_not_protected(tmp_path):
    # Contrast: a home-only plugin lives outside any git tree, so no merge can
    # protect it — the reason the panes were lost. The guard flags it.
    home = tmp_path / "home"
    (home / "plugins" / "scene-builder").mkdir(parents=True)
    _write_profile(home, "solara", ["scene-builder"])
    empty_fork_plugins = tmp_path / "fork" / "plugins"
    empty_fork_plugins.mkdir(parents=True)
    rows = audit(home, empty_fork_plugins)
    assert [r.name for r in at_risk(rows)] == ["scene-builder"]
