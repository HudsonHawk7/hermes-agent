"""The enabled-but-untracked drift guard behind ``hermes plugins audit``.

Encodes the lesson that lost the Force media panes: a plugin a profile enables
survives an update only if it is bundled in the fork or a pinned install. A
home-only copy is wiped. This test also pins the invariant that the three panes
this PR bundles read as tracked, not at-risk.
"""
from __future__ import annotations

import json
from pathlib import Path

from hermes_cli.plugin_audit import BUNDLED, MISSING, PINNED, UNREADABLE, UNTRACKED, at_risk, audit


def _write_profile(home: Path, name: str, enabled: list[str]) -> None:
    cfg = home / "profiles" / name
    cfg.mkdir(parents=True, exist_ok=True)
    body = "plugins:\n  enabled:\n" + "".join(f"    - {e}\n" for e in enabled)
    (cfg / "config.yaml").write_text(body, encoding="utf-8")


def test_classifies_each_enabled_plugin(tmp_path):
    home = tmp_path / "home"
    bundled = tmp_path / "fork" / "plugins"
    (bundled / "kalshi_desk").mkdir(parents=True)          # bundled in the fork
    (home / "plugins").mkdir(parents=True)
    (home / "plugins" / "conduit_push").mkdir()            # third-party impl on disk
    (home / "plugins" / ".install-metadata.json").write_text(
        json.dumps({"conduit_push": {"source": "https://example/x.git", "revision": "abc"}}),
        encoding="utf-8",
    )
    (home / "plugins" / "scene-builder").mkdir()           # home-only copy, untracked
    _write_profile(home, "grandmaster", ["kalshi_desk", "conduit_push", "scene-builder", "ghost"])

    rows = {r.name: r for r in audit(home, bundled)}
    assert rows["kalshi_desk"].status == BUNDLED
    assert rows["conduit_push"].status == PINNED
    assert rows["scene-builder"].status == UNTRACKED
    assert rows["ghost"].status == MISSING  # enabled, no implementation anywhere

    risky = {r.name for r in at_risk(audit(home, bundled))}
    assert risky == {"scene-builder", "ghost"}


def test_clean_home_has_no_drift(tmp_path):
    home = tmp_path / "home"
    bundled = tmp_path / "fork" / "plugins"
    for name in ("kalshi_desk", "avatar-map"):
        (bundled / name).mkdir(parents=True)
    _write_profile(home, "grandmaster", ["kalshi_desk"])
    _write_profile(home, "solara", ["avatar-map"])
    assert at_risk(audit(home, bundled)) == []


def test_nested_bundled_key_resolves_as_bundled(tmp_path):
    # Enabled keys for nested bundled plugins are path-style (image_gen/openai).
    # A flat directory-name set would miss them and cry wolf; resolve by path.
    home = tmp_path / "home"
    bundled = tmp_path / "fork" / "plugins"
    (bundled / "image_gen" / "openai").mkdir(parents=True)
    (bundled / "memory" / "honcho").mkdir(parents=True)
    _write_profile(home, "grandmaster", ["image_gen/openai", "memory/honcho"])
    rows = {r.name: r.status for r in audit(home, bundled)}
    assert rows == {"image_gen/openai": BUNDLED, "memory/honcho": BUNDLED}
    assert at_risk(audit(home, bundled)) == []


def test_unreadable_profile_config_is_flagged_not_skipped(tmp_path):
    # A config the guard cannot parse must surface loudly, never be skipped: a
    # silent skip makes --ci go green on a profile it never actually audited.
    home = tmp_path / "home"
    bundled = tmp_path / "fork" / "plugins"
    bundled.mkdir(parents=True)
    cfg = home / "profiles" / "grandmaster"
    cfg.mkdir(parents=True)
    (cfg / "config.yaml").write_text("plugins:\n  enabled: [unclosed\n", encoding="utf-8")
    rows = audit(home, bundled)
    assert [r.status for r in rows] == [UNREADABLE]
    assert at_risk(rows) == rows  # --ci must fail on it


def test_unreadable_install_metadata_is_flagged(tmp_path):
    home = tmp_path / "home"
    bundled = tmp_path / "fork" / "plugins"
    bundled.mkdir(parents=True)
    (home / "plugins").mkdir(parents=True)
    (home / "plugins" / ".install-metadata.json").write_text("{bad json", encoding="utf-8")
    _write_profile(home, "grandmaster", [])
    rows = audit(home, bundled)
    assert [r.status for r in rows] == [UNREADABLE]
    assert at_risk(rows) == rows


def test_bundled_panes_resolve_against_the_real_fork(tmp_path):
    # The three panes this PR bundles must read as tracked, never at-risk.
    fork_plugins = Path(__file__).resolve().parents[2] / "plugins"
    home = tmp_path / "home"
    _write_profile(home, "grandmaster", ["kalshi_desk", "scene-builder", "avatar-map"])
    rows = {r.name: r.status for r in audit(home, fork_plugins)}
    assert rows == {"kalshi_desk": BUNDLED, "scene-builder": BUNDLED, "avatar-map": BUNDLED}
