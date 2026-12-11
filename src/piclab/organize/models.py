"""Data models shared by the media organizer."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Final

from piclab.digikam.models import MediaItem

RAW_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {
        ".3fr",
        ".ari",
        ".arw",
        ".bay",
        ".cr2",
        ".cr3",
        ".crw",
        ".dcr",
        ".dcs",
        ".dng",
        ".drf",
        ".eip",
        ".erf",
        ".fff",
        ".gpr",
        ".iiq",
        ".k25",
        ".kdc",
        ".mdc",
        ".mef",
        ".mos",
        ".mrw",
        ".nef",
        ".nrw",
        ".orf",
        ".pef",
        ".ptx",
        ".pxn",
        ".r3d",
        ".raf",
        ".raw",
        ".rw2",
        ".rwl",
        ".rwz",
        ".sr2",
        ".srf",
        ".srw",
        ".x3f",
    }
)
"""Recognized proprietary raw image extensions, lower case."""

STANDARD_MEDIA_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {
        ".3gp",
        ".avi",
        ".avif",
        ".bmp",
        ".gif",
        ".heic",
        ".heif",
        ".jpeg",
        ".jpg",
        ".m2ts",
        ".m4v",
        ".mkv",
        ".mov",
        ".mp4",
        ".mpeg",
        ".mpg",
        ".mts",
        ".png",
        ".tif",
        ".tiff",
        ".webm",
        ".webp",
        ".wmv",
    }
)
"""Recognized non-raw image and video extensions, lower case."""

MEDIA_EXTENSIONS: Final[frozenset[str]] = RAW_EXTENSIONS | STANDARD_MEDIA_EXTENSIONS
"""All recognized media extensions, lower case."""

SIDECAR_EXTENSIONS: Final[frozenset[str]] = frozenset({".gcd", ".xmp"})
"""Recognized sidecar extensions, lower case."""


class AssetRole(StrEnum):
    """The role a source file plays inside an asset unit."""

    RAW = "raw"
    XMP = "xmp"
    GCD = "gcd"
    EDIT_EXPORT = "edit_export"
    CAM_EXPORT = "cam_export"
    STANDARD_MEDIA = "standard_media"


ROLE_SORT_ORDER: Final[dict[AssetRole, int]] = {
    AssetRole.EDIT_EXPORT: 0,
    AssetRole.CAM_EXPORT: 1,
    AssetRole.STANDARD_MEDIA: 2,
    AssetRole.RAW: 3,
    AssetRole.XMP: 4,
    AssetRole.GCD: 5,
}
"""Deterministic member order used when rendering and planning units."""


@dataclass(frozen=True, slots=True)
class SourceFile:
    """One discovered source file and its classified role.

    Attributes:
        path: Absolute path to the source file.
        role: Classified role inside the asset unit.
        source_stem: Filename stem shared by the unit, with markers and known
            paired extensions removed.
        extension: Final extension including the leading dot, in its original
            case.
        paired_extension: For XMP and GCD sidecars, the known media extension
            that preceded the sidecar suffix, in its original case.
    """

    path: Path
    role: AssetRole
    source_stem: str
    extension: str
    paired_extension: str | None = None

    @property
    def name(self) -> str:
        """Return the source filename."""
        return self.path.name

    @property
    def parent(self) -> Path:
        """Return the containing source directory."""
        return self.path.parent

    @property
    def is_sidecar(self) -> bool:
        """Return whether the file is an XMP or GCD sidecar."""
        return self.role in (AssetRole.XMP, AssetRole.GCD)


@dataclass(frozen=True, slots=True)
class AssetUnit:
    """A group of source files that share a directory and source stem.

    Attributes:
        parent: Source directory containing every member.
        source_stem: Human-readable source stem for diagnostics.
        files: Members sorted by role priority and filename.
    """

    parent: Path
    source_stem: str
    files: tuple[SourceFile, ...]

    @property
    def media_files(self) -> tuple[SourceFile, ...]:
        """Return non-sidecar members, including raw files."""
        return tuple(source for source in self.files if not source.is_sidecar)

    @property
    def sidecar_files(self) -> tuple[SourceFile, ...]:
        """Return XMP and GCD members."""
        return tuple(source for source in self.files if source.is_sidecar)

    @property
    def has_media(self) -> bool:
        """Return whether the unit contains at least one non-sidecar file."""
        return bool(self.media_files)

    @property
    def is_orphan(self) -> bool:
        """Return whether the unit contains only sidecar files."""
        return not self.has_media

    @property
    def sort_key(self) -> tuple[str, str, str]:
        """Return a deterministic ordering key for planning."""
        return str(self.parent), self.source_stem.casefold(), self.source_stem

    def files_with_role(self, role: AssetRole) -> tuple[SourceFile, ...]:
        """Return the members that have ``role``.

        Args:
            role: Role to select.

        Returns:
            Matching members in their existing deterministic order.
        """
        return tuple(source for source in self.files if source.role is role)


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    """The outcome of scanning a media workspace.

    Attributes:
        root: Resolved workspace root.
        units: Discovered asset units in deterministic order.
        unknown_files: Non-media files that were left untouched.
    """

    root: Path
    units: tuple[AssetUnit, ...]
    unknown_files: tuple[Path, ...]

    @property
    def orphan_units(self) -> tuple[AssetUnit, ...]:
        """Return units that contain only sidecar files."""
        return tuple(unit for unit in self.units if unit.is_orphan)


@dataclass(frozen=True, slots=True)
class UnitMetadata:
    """Database-derived metadata for one asset unit.

    Attributes:
        timestamp: Common capture timestamp.
        is_collection: Whether the unit belongs to a collection.
        album_labels: Leaf labels found under an ``Album`` tag.
        event_labels: Leaf labels found under an ``Event`` tag.
        item_ids: Database item ids for resolved members.
        missing_members: Members without a database row.
    """

    timestamp: datetime
    is_collection: bool
    album_labels: tuple[str, ...]
    event_labels: tuple[str, ...]
    item_ids: tuple[int, ...]
    missing_members: tuple[SourceFile, ...]

    @property
    def label_candidates(self) -> tuple[str, ...]:
        """Return labels with Album taking priority over Event."""
        return self.album_labels if self.album_labels else self.event_labels


def source_member_key(source: SourceFile) -> tuple[int, str, str]:
    """Return a deterministic ordering key for a source file member."""
    return (
        ROLE_SORT_ORDER[source.role],
        source.name.casefold(),
        source.name,
    )


def promote_camera_exports(files: tuple[SourceFile, ...]) -> tuple[SourceFile, ...]:
    """Promote standard-media members to camera exports when they are paired.

    Args:
        files: Members of one asset unit.

    Returns:
        The same members with standard media reclassified when the unit also
        contains a raw file, an edit export, a greycard sidecar, or another
        media candidate.
    """
    media = [source for source in files if source.role is AssetRole.STANDARD_MEDIA]
    promoted = len(media) > 1 or any(
        source.role in (AssetRole.RAW, AssetRole.GCD, AssetRole.EDIT_EXPORT) for source in files
    )
    if not promoted:
        return files
    return tuple(
        replace(source, role=AssetRole.CAM_EXPORT)
        if source.role is AssetRole.STANDARD_MEDIA
        else source
        for source in files
    )


def media_item_summary(item: MediaItem) -> str:
    """Return a compact diagnostic label for a database media item.

    Args:
        item: Database item.

    Returns:
        The item name followed by its id.
    """
    return f"{item.name} (#{item.id})"
