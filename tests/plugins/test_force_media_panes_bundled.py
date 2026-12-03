"""Bundling-integrity guards for the Force media panes.

kalshi_desk, scene-builder and avatar-map used to live untracked in the home
plugins dir, so every ``hermes update`` wiped them. They are bundled in the fork
now. These tests keep that bundling honest:

* the panes stay git-tracked with the files a bundled plugin needs,
* the vendored ``force_media_core`` and the ``_desktop_bundle`` shim stay
  byte-identical across the three panes (no silent drift between copies),
* the manifest ``name`` keeps matching the dir name (the per-profile enable key),
* the desktop materializer lands a fresh build even when git gives the source an
  old mtime, and skips an identical write so it does not churn the file the
  desktop watches.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "plugins"
PANES = ["kalshi_desk", "scene-builder", "avatar-map"]


def _digest_tree(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            rel = str(p.relative_to(root)).replace("\\", "/")
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _load(pane: str, module: str):
    path = PLUGINS / pane / f"{module}.py"
    name = f"_bundletest_{pane}_{module}".replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_panes_exist_with_required_files():
    for pane in PANES:
        d = PLUGINS / pane
        assert (d / "plugin.yaml").is_file(), pane
        assert (d / "__init__.py").is_file(), pane
        assert (d / "desktop" / "plugin.js").is_file(), pane
        assert (d / "force_media_core" / "__init__.py").is_file(), pane
        assert (d / "_desktop_bundle.py").is_file(), pane


def test_panes_are_git_tracked():
    # The whole point: an untracked file is wiped on update. Guard the files a
    # bundled plugin cannot survive without.
    for pane in PANES:
        proc = subprocess.run(
            ["git", "ls-files", "-z", f"plugins/{pane}"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        tracked = set(proc.stdout.split("\0"))
        for req in (
            f"plugins/{pane}/plugin.yaml",
            f"plugins/{pane}/__init__.py",
            f"plugins/{pane}/_desktop_bundle.py",
            f"plugins/{pane}/desktop/plugin.js",
            f"plugins/{pane}/force_media_core/__init__.py",
        ):
            assert req in tracked, f"{req} is not git-tracked (an update would wipe it)"


def test_manifest_name_matches_dir_name():
    import hermes_yaml

    for pane in PANES:
        manifest = hermes_yaml.safe_load((PLUGINS / pane / "plugin.yaml").read_text(encoding="utf-8"))
        assert manifest["name"] == pane, (pane, manifest.get("name"))


def test_vendored_core_identical_across_panes():
    digests = {pane: _digest_tree(PLUGINS / pane / "force_media_core") for pane in PANES}
    base = digests[PANES[0]]
    assert base, "force_media_core is empty"
    for pane in PANES[1:]:
        assert digests[pane] == base, f"force_media_core drifted in {pane}"


def test_desktop_shim_identical_across_panes():
    data = {pane: (PLUGINS / pane / "_desktop_bundle.py").read_bytes() for pane in PANES}
    base = data[PANES[0]]
    for pane in PANES[1:]:
        assert data[pane] == base, f"_desktop_bundle.py drifted in {pane}"


def test_materialize_drops_plugin_js(tmp_path):
    home = tmp_path / "home"
    for pane in PANES:
        shim = _load(pane, "_desktop_bundle")
        dest = shim.materialize_desktop_half(hermes_home=str(home))
        assert dest is not None, pane
        landed = home / "plugins" / pane / "desktop" / "plugin.js"
        assert landed.is_file(), pane
        assert landed.read_bytes() == (PLUGINS / pane / "desktop" / "plugin.js").read_bytes(), pane
        # No manifest in the home dir: a plugin.yaml there would make the Python
        # loader treat this as a same-named user plugin that shadows the bundled
        # one (it has no __init__.py) and load zero tools on the next start.
        assert not (home / "plugins" / pane / "plugin.yaml").exists(), pane


def test_materialize_does_not_shadow_the_bundled_pane_on_reload(tmp_path):
    # The run-2 regression: the materializer writes the desktop half into the home
    # plugins dir on every register. A second discovery must still resolve each
    # pane to the BUNDLED copy — not a home copy that would fail to load. This runs
    # the real discovery (collect_directory_manifests + resolve_manifest_winners)
    # twice, the exact path that broke when the materializer also wrote plugin.yaml.
    from hermes_cli.plugins_discovery import (
        collect_directory_manifests,
        resolve_manifest_winners,
    )

    home = tmp_path / "home"
    (home / "plugins").mkdir(parents=True)
    for pane in PANES:
        shim = _load(pane, "_desktop_bundle")
        shim.materialize_desktop_half(hermes_home=str(home))
        shim.materialize_desktop_half(hermes_home=str(home))  # a second register pass

    winners = resolve_manifest_winners(collect_directory_manifests(user_home=home))
    for pane in PANES:
        assert pane in winners, f"{pane} fell out of discovery after materialize"
        assert winners[pane].source == "bundled", (
            f"{pane} resolved to a {winners[pane].source} copy at {winners[pane].path}; "
            "a home manifest shadowed the bundled pane and it would load zero tools"
        )
        assert not (home / "plugins" / pane / "plugin.yaml").exists(), pane


def test_copy_lands_new_content_even_with_old_source_mtime(tmp_path):
    # A git checkout stamps the new plugin.js with an old mtime; a mtime-only sync
    # would leave the pane on the previous build. We compare content, so it lands.
    shim = _load(PANES[0], "_desktop_bundle")
    src = tmp_path / "src.js"
    dst = tmp_path / "out" / "plugin.js"
    dst.parent.mkdir(parents=True)
    dst.write_bytes(b"OLD BUILD")
    src.write_bytes(b"NEW BUILD")
    old = time.time() - 86400
    os.utime(src, (old, old))
    shim._copy_when_free(src, dst)
    assert dst.read_bytes() == b"NEW BUILD"


def test_copy_skips_identical_content(tmp_path):
    # Seven per-profile registers must not churn the file the desktop watches.
    shim = _load(PANES[0], "_desktop_bundle")
    src = tmp_path / "src.js"
    dst = tmp_path / "out" / "plugin.js"
    dst.parent.mkdir(parents=True)
    src.write_bytes(b"SAME")
    dst.write_bytes(b"SAME")
    before = dst.stat().st_mtime_ns
    time.sleep(0.02)
    shim._copy_when_free(src, dst)
    assert dst.stat().st_mtime_ns == before, "identical content should not be rewritten"
    assert not list(dst.parent.glob("*.fm-tmp")), "no temp file should be left behind"
