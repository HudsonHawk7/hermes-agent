"""Drift guard: find plugins a profile enables that the fork does not track.

The Force media panes were lost on every ``hermes update`` because they lived
untracked in the home plugins dir. A plugin survives an update only if it is

* bundled in the fork (``plugins/<name>/``, git-tracked), or
* a pinned install recorded in ``.install-metadata.json`` (re-fetched on update).

Anything else a profile enables is a home-only copy that an update will wipe.

``hermes plugins audit`` runs this against the live home. A committed test runs
the same logic against synthetic homes, so a future plugin enabled without being
tracked is caught before it can be lost.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

BUNDLED = "bundled"
PINNED = "pinned"
UNTRACKED = "untracked"
MISSING = "missing"
AT_RISK = (UNTRACKED, MISSING)


@dataclass(frozen=True)
class EnabledPlugin:
    """One plugin as one profile enables it, classified by how it survives an update."""

    name: str
    profile: str
    status: str
    detail: str

    @property
    def at_risk(self) -> bool:
        return self.status in AT_RISK


def _enabled_by_profile(home: Path) -> list[tuple[str, str]]:
    import hermes_yaml

    configs: list[tuple[str, Path]] = []
    root = home / "config.yaml"
    if root.is_file():
        configs.append(("<root>", root))
    pdir = home / "profiles"
    if pdir.is_dir():
        for prof in sorted(p for p in pdir.iterdir() if p.is_dir()):
            cfg = prof / "config.yaml"
            if cfg.is_file():
                configs.append((prof.name, cfg))
    out: list[tuple[str, str]] = []
    for profile, cfg in configs:
        try:
            data = hermes_yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
        except Exception:
            continue
        enabled = ((data.get("plugins") or {}).get("enabled")) or []
        for name in enabled:
            out.append((profile, str(name)))
    return out


def _pinned_names(home: Path) -> set[str]:
    names: set[str] = set()
    metas = [home / "plugins" / ".install-metadata.json"]
    pdir = home / "profiles"
    if pdir.is_dir():
        metas += [p / "plugins" / ".install-metadata.json" for p in pdir.iterdir() if p.is_dir()]
    for meta in metas:
        if meta.is_file():
            try:
                names |= set(json.loads(meta.read_text(encoding="utf-8")))
            except Exception:
                pass
    return names


def _impl_on_disk(home: Path, profile: str, name: str) -> bool:
    if (home / "plugins" / name).is_dir():
        return True
    return profile != "<root>" and (home / "profiles" / profile / "plugins" / name).is_dir()


def audit(home: Path, bundled_dir: Path, *, bundled_names: set[str] | None = None) -> list[EnabledPlugin]:
    """Classify every plugin enabled in any profile under ``home``.

    ``bundled_names`` can be passed to avoid scanning ``bundled_dir`` (tests).
    """
    if bundled_names is None:
        bundled_names = {d.name for d in bundled_dir.iterdir() if d.is_dir()} if bundled_dir.is_dir() else set()
    pinned = _pinned_names(home)
    rows: list[EnabledPlugin] = []
    for profile, name in _enabled_by_profile(home):
        if name in bundled_names:
            rows.append(EnabledPlugin(name, profile, BUNDLED, "tracked in the fork"))
        elif name in pinned:
            rows.append(EnabledPlugin(name, profile, PINNED, "pinned install, re-fetched on update"))
        elif _impl_on_disk(home, profile, name):
            rows.append(EnabledPlugin(name, profile, UNTRACKED, "home-only copy — an update will wipe it"))
        else:
            rows.append(EnabledPlugin(name, profile, MISSING, "enabled but no implementation on disk"))
    return rows


def at_risk(rows: list[EnabledPlugin]) -> list[EnabledPlugin]:
    return [r for r in rows if r.at_risk]
