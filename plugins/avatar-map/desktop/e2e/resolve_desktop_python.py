"""Resolve the Desktop interpreter the way the live Desktop does.

Live Desktop (apps/desktop/electron/source-python.ts + source-backend.ts) uses
HERMES_DESKTOP_PYTHON when that file exists, else the checkout venv, else the
install record: <hermes-root>/installs/<sha16(project_root)>/facts.json
packages.venv.environment (pm/environments.py::_recorded_venv).

A missing path is a named error. Never a hard-coded env hash.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path


class DesktopPythonError(Exception):
    """The Desktop interpreter is missing or unreadable."""


def _install_key(project_root: Path) -> str:
    canonical = str(Path(project_root).resolve())
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _python_in_venv(venv: Path) -> Path | None:
    if not (venv / "pyvenv.cfg").is_file():
        return None
    for rel in (("Scripts", "python.exe"), ("bin", "python")):
        candidate = venv / rel[0] / rel[1]
        if candidate.is_file():
            return candidate.resolve()
    return None


def _python_from_facts(facts: Path) -> Path | None:
    try:
        data = json.loads(facts.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    try:
        value = data.get("packages", {}).get("venv", {}).get("environment")
    except AttributeError:
        return None
    if not isinstance(value, str):
        return None
    return _python_in_venv(Path(value))


def _default_hermes_roots(project_root: Path) -> list[Path]:
    roots: list[Path] = []
    parent = project_root.resolve().parent
    roots.append(parent)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(Path(local) / "hermes")
    seen: set[str] = set()
    unique: list[Path] = []
    for root in roots:
        key = str(root)
        if key in seen:
            continue
        seen.add(key)
        unique.append(root)
    return unique


def resolve_desktop_python(env_python=None, desktop_root=None, hermes_root=None) -> Path:
    if env_python:
        path = Path(env_python)
        if path.is_file():
            return path.resolve()
        raise DesktopPythonError(f"Desktop interpreter is missing: {path}")
    if not desktop_root:
        raise DesktopPythonError("Desktop interpreter: HERMES_DESKTOP_ROOT is missing")
    project_root = Path(desktop_root).resolve().parent.parent
    key = _install_key(project_root)
    roots = [Path(hermes_root)] if hermes_root else _default_hermes_roots(project_root)
    for root in roots:
        found = _python_from_facts(root / "installs" / key / "facts.json")
        if found is not None:
            return found
    for name in ("venv", ".venv"):
        found = _python_in_venv(project_root / name)
        if found is not None:
            return found
    raise DesktopPythonError(
        "Desktop interpreter not found (facts.json / install record / checkout venv)"
    )


def main() -> int:
    try:
        found = resolve_desktop_python(
            env_python=os.environ.get("HERMES_DESKTOP_PYTHON") or None,
            desktop_root=os.environ.get("HERMES_DESKTOP_ROOT") or None,
            hermes_root=os.environ.get("HERMES_INSTALL_ROOT") or None,
        )
    except DesktopPythonError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    sys.stdout.write(str(found))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
