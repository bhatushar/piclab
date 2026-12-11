"""Discover, classify, and group source files into asset units."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

from .errors import UnsupportedSourceError, WithinUnitCollisionError
from .models import (
    MEDIA_EXTENSIONS,
    RAW_EXTENSIONS,
    STANDARD_MEDIA_EXTENSIONS,
    AssetRole,
    AssetUnit,
    DiscoveryResult,
    SourceFile,
    promote_camera_exports,
    source_member_key,
)

JOURNAL_DIRECTORY: Final[str] = ".piclab-organize"
"""Journal directory excluded from source discovery."""

OUTPUT_DIRECTORIES: Final[tuple[str, str]] = ("library", "collection")
"""Output roots excluded from source discovery."""

GREYCARD_MARKER: Final[str] = ".greycard"
"""Marker inserted before the final extension of an edit export."""


def discover(root: str | Path) -> DiscoveryResult:
    """Scan a workspace and group its files into asset units.

    Hidden entries, symlinks, the journal directory, and both output roots are
    excluded. Non-media files are reported as unknown and left untouched.

    Args:
        root: Workspace to scan.

    Returns:
        The discovered units and unknown files.

    Raises:
        UnsupportedSourceError: If the workspace is missing or not a directory.
        WithinUnitCollisionError: If one unit has duplicate role and extension
            combinations.
    """
    workspace = Path(root).expanduser().resolve()
    if not workspace.exists():
        raise UnsupportedSourceError(f"Workspace does not exist: {workspace}")
    if not workspace.is_dir():
        raise UnsupportedSourceError(f"Workspace is not a directory: {workspace}")

    excluded = tuple(workspace / name for name in (*OUTPUT_DIRECTORIES, JOURNAL_DIRECTORY))
    sources: list[SourceFile] = []
    unknown: list[Path] = []

    for dirpath, dirnames, filenames in os.walk(workspace, followlinks=False):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name for name in dirnames if not _skip_directory(current / name, excluded)
        )
        for filename in sorted(filenames):
            path = current / filename
            if _skip_file(path, excluded):
                continue
            source = classify_file(path)
            if source is None:
                unknown.append(path)
            else:
                sources.append(source)

    return DiscoveryResult(
        root=workspace,
        units=group_units(sources),
        unknown_files=tuple(unknown),
    )


def classify_file(path: str | Path) -> SourceFile | None:
    """Classify one filename without reading its contents.

    Classification order is ``.greycard`` edit exports, XMP sidecars, GCD
    sidecars, raw media, and standard media.

    Args:
        path: File path or filename to classify.

    Returns:
        The classified source file, or ``None`` for a non-media file.
    """
    source_path = Path(path)
    name = source_path.name
    extension = source_path.suffix
    if not extension:
        return None

    lowered = extension.casefold()
    stem = name[: -len(extension)]

    if lowered not in (".gcd", ".xmp"):
        if stem.casefold().endswith(GREYCARD_MARKER):
            base = stem[: -len(GREYCARD_MARKER)]
            if not base:
                return None
            return SourceFile(
                path=source_path,
                role=AssetRole.EDIT_EXPORT,
                source_stem=base,
                extension=extension,
            )
        if lowered in RAW_EXTENSIONS:
            return SourceFile(
                path=source_path,
                role=AssetRole.RAW,
                source_stem=stem,
                extension=extension,
            )
        if lowered in STANDARD_MEDIA_EXTENSIONS:
            return SourceFile(
                path=source_path,
                role=AssetRole.STANDARD_MEDIA,
                source_stem=stem,
                extension=extension,
            )
        return None

    role = AssetRole.XMP if lowered == ".xmp" else AssetRole.GCD
    paired_extension: str | None = None
    source_stem = stem
    preceding = Path(stem).suffix
    if preceding and preceding.casefold() in MEDIA_EXTENSIONS:
        candidate_stem = stem[: -len(preceding)]
        if not candidate_stem:
            return None
        paired_extension = preceding
        source_stem = candidate_stem

    return SourceFile(
        path=source_path,
        role=role,
        source_stem=source_stem,
        extension=extension,
        paired_extension=paired_extension,
    )


def group_units(sources: list[SourceFile]) -> tuple[AssetUnit, ...]:
    """Group classified files by parent directory and case-folded stem.

    Args:
        sources: Classified source files.

    Returns:
        Asset units in deterministic order.

    Raises:
        WithinUnitCollisionError: If one unit has duplicate role and extension
            combinations.
    """
    groups: dict[tuple[Path, str], list[SourceFile]] = {}
    for source in sources:
        key = (source.parent, source.source_stem.casefold())
        groups.setdefault(key, []).append(source)

    units: list[AssetUnit] = []
    for members in groups.values():
        ordered = tuple(sorted(members, key=source_member_key))
        _validate_members(ordered)
        files = promote_camera_exports(ordered)
        source_stem = min(
            (source.source_stem for source in files),
            key=lambda value: (value.casefold(), value),
        )
        units.append(
            AssetUnit(
                parent=ordered[0].parent,
                source_stem=source_stem,
                files=files,
            )
        )

    return tuple(sorted(units, key=lambda unit: unit.sort_key))


def _skip_directory(path: Path, excluded: tuple[Path, ...]) -> bool:
    """Return whether a directory must not be scanned."""
    if path.name.startswith("."):
        return True
    if path.is_symlink():
        return True
    return any(path == target or path.is_relative_to(target) for target in excluded)


def _skip_file(path: Path, excluded: tuple[Path, ...]) -> bool:
    """Return whether a file must not be classified."""
    if path.name.startswith("."):
        return True
    if path.is_symlink():
        return True
    return any(path == target or path.is_relative_to(target) for target in excluded)


def _validate_members(members: tuple[SourceFile, ...]) -> None:
    """Reject duplicate role and extension combinations within one unit."""
    seen: set[tuple[AssetRole, str, str]] = set()
    for source in members:
        key = (
            source.role,
            source.extension.casefold(),
            (source.paired_extension or "").casefold(),
        )
        if key in seen:
            message = f"{source.path}: duplicate {source.role.value} member"
            raise WithinUnitCollisionError(f"{message} with extension {source.extension!r}")
        seen.add(key)
