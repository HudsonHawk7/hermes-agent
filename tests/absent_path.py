"""A missing path that is not a Windows drive-root path.

A leading-slash path is drive-relative on Windows, so a test that wants a
binary or file that is not there must not use one. This helper returns a
path under the temp dir and does not create it.
"""
from __future__ import annotations

import tempfile
from pathlib import Path


def absent(*parts: str) -> Path:
    """Return a path under the temp dir. Does not create it."""
    return Path(tempfile.gettempdir()) / "hermes-test-absent" / Path(*parts)
