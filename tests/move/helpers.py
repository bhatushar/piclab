"""Shared helpers for move command tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from piclab.move import fsops


def write_file(root: Path, relative: str, data: bytes) -> Path:
    """Write ``data`` to ``root / relative`` and return the path."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def snapshot(root: Path) -> dict[str, str]:
    """Return a content snapshot of a directory tree.

    Files map to their hex-encoded bytes, directories to ``<dir>``, and
    symlinks to ``<link:target>``. The ``.piclab-move`` state directory is
    excluded so comparisons cover the visible tree only.
    """
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix()):
        if ".piclab-move" in path.relative_to(root).parts:
            continue
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            result[relative] = f"<link:{os.readlink(path)}>"
        elif path.is_dir():
            result[relative] = "<dir>"
        else:
            result[relative] = path.read_bytes().hex()
    return result


def force_cross_device(monkeypatch: pytest.MonkeyPatch, destination: Path) -> None:
    """Pretend ``destination`` lives on another filesystem.

    The patch applies to discovery and execution alike so planning and journal
    agree on the destination device.
    """
    real = fsops.device_of
    root = destination.resolve()

    def fake(path: Path) -> int:
        candidate = Path(path)
        if candidate == root or candidate.is_relative_to(root):
            return -1
        return real(candidate)

    monkeypatch.setattr(fsops, "device_of", fake)
