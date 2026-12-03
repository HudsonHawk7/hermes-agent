"""Drift guard: find plugins a profile enables that the fork does not track.

The Force media panes were lost on every ``hermes update`` because they lived
untracked in the home plugins dir. A plugin survives an update only if it is

* bundled in the fork (``plugins/<name>/``, git-tracked), or
* a pinned install recorded in ``.install-metadata.json`` (re-fetched on update).

Anything else a profile enables is a home-only copy that an update will wipe.

Enabled keys are path-style for nested bundled plugins (``image_gen/openai``),
so a key is resolved against the bundled tree the way the loader does, not by a
flat directory-name set. An unreadable profile config or install-metadata file
is surfaced as its own at-risk row, never silently skipped: a drift guard that
goes green on a config it could not read is worse than none.

``hermes plugins audit`` runs this against the live home. A committed test runs
the same logic against synthetic homes, so a future plugin enabled without being
tracked is caught before it can be lost.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ruamel.yaml.error import YAMLError

BUNDLED = "bundled"
PINNED = "pinned"
UNTRACKED = "untracked"
MISSING = "missing"
UNREADABLE = "unreadable"
AT_RISK = (UNTRACKED, MISSING, UNREADABLE)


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


def _profile_configs(home: Path) -> list[tuple[str, Path]]:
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
    return configs


def _enabled_in(cfg: Path) -> list[str]:
    import hermes_yaml

    data = hermes_yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
    enabled = ((data.get("plugins") or {}).get("enabled")) or []
    return [str(name) for name in enabled]


def _pinned(home: Path) -> tuple[set[str], list[EnabledPlugin]]:
    """Return the pinned-install names, plus an at-risk row for each unreadable metadata file."""
    names: set[str] = set()
    errors: list[EnabledPlugin] = []
    metas: list[tuple[str, Path]] = [("<root>", home / "plugins" / ".install-metadata.json")]
    pdir = home / "profiles"
    if pdir.is_dir():
        for prof in sorted(p for p in pdir.iterdir() if p.is_dir()):
            metas.append((prof.name, prof / "plugins" / ".install-metadata.json"))
    for profile, meta in metas:
        if not meta.is_file():
            continue
        try:
            names |= set(json.loads(meta.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as err:
            errors.append(EnabledPlugin(
                ".install-metadata.json", profile, UNREADABLE,
                f"could not read install metadata: {err}"))
    return names, errors


def _is_bundled(bundled_dir: Path, name: str, bundled_names: set[str] | None) -> bool:
    """Resolve an enabled key against the bundled tree, flat or nested (``image_gen/openai``)."""
    if bundled_names is not None:
        return name in bundled_names
    if not bundled_dir.is_dir():
        return False
    rel = name.strip().strip("/")
    if not rel or rel.startswith(".."):
        return False
    target = bundled_dir / rel
    if not target.is_dir():
        return False
    try:
        target.resolve().relative_to(bundled_dir.resolve())
    except (OSError, ValueError):
        return False
    return True


def _impl_on_disk(home: Path, profile: str, name: str) -> bool:
    if (home / "plugins" / name).is_dir():
        return True
    return profile != "<root>" and (home / "profiles" / profile / "plugins" / name).is_dir()


def audit(home: Path, bundled_dir: Path, *, bundled_names: set[str] | None = None) -> list[EnabledPlugin]:
    """Classify every plugin enabled in any profile under ``home``.

    ``bundled_names`` can be passed to force flat-name membership (tests);
    otherwise keys resolve as paths against ``bundled_dir``.
    """
    pinned, rows = _pinned(home)
    for profile, cfg in _profile_configs(home):
        try:
            names = _enabled_in(cfg)
        except (OSError, UnicodeDecodeError, YAMLError) as err:
            rows.append(EnabledPlugin(
                cfg.name, profile, UNREADABLE, f"could not read config.yaml: {err}"))
            continue
        for name in names:
            if _is_bundled(bundled_dir, name, bundled_names):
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
