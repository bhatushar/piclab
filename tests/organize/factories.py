"""Helpers for building synthetic organizer workspaces."""

from __future__ import annotations

from pathlib import Path


def write_file(root: Path, relative: str, data: bytes = b"synthetic") -> Path:
    """Create a file below ``root`` and return its path."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def make_dir(root: Path, relative: str) -> Path:
    """Create a directory below ``root`` and return its path."""
    path = root / relative
    path.mkdir(parents=True, exist_ok=True)
    return path
