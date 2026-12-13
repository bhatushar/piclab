"""Data models for the ``piclab move`` command."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class EntryKind(StrEnum):
    """Filesystem object kinds the move command understands."""

    FILE = "file"
    DIRECTORY = "directory"
    SYMLINK = "symlink"


class VerifyMode(StrEnum):
    """How copied bytes are verified before a source is removed."""

    HASH = "hash"
    SIZE = "size"


class IssueKind(StrEnum):
    """Reasons a plan can be blocked before anything is moved."""

    FILE_CONFLICT = "file-conflict"
    DIRECTORY_CONFLICT = "directory-conflict"
    NAME_COLLISION = "name-collision"
    UNSUPPORTED_ENTRY = "unsupported-entry"
    HARDLINK_SET = "hardlink-set"
    OVERLAP = "overlap"
    MISSING_PATH = "missing-path"
    MULTIPLE_FILESYSTEMS = "multiple-filesystems"
    INSUFFICIENT_SPACE = "insufficient-space"
    ACTIVE_JOURNAL = "active-journal"
    UNREADABLE = "unreadable"


@dataclass(frozen=True, slots=True)
class Entry:
    """One entry below the source root.

    Attributes:
        relative: Path relative to the source root.
        kind: File, directory, or symlink.
        size: ``lstat`` size in bytes. Zero for directories.
        mtime_ns: Modification time in nanoseconds from ``lstat``.
        mode: Permission and type bits from ``lstat``.
        device: Filesystem device identifier from ``lstat``.
        inode: Inode number from ``lstat``.
        link_target: Symlink target when ``kind`` is ``SYMLINK``.
        nlink: Hard link count from ``lstat``.
    """

    relative: Path
    kind: EntryKind
    size: int = 0
    mtime_ns: int = 0
    mode: int = 0
    device: int = 0
    inode: int = 0
    link_target: str | None = None
    nlink: int = 1


@dataclass(frozen=True, slots=True)
class Issue:
    """One reason a plan cannot be applied.

    Attributes:
        kind: Machine-readable issue category.
        source: Source path involved in the issue.
        destination: Destination path involved, when one exists.
        detail: Human-readable explanation.
    """

    kind: IssueKind
    source: Path
    destination: Path | None
    detail: str


@dataclass(frozen=True, slots=True)
class MoveOptions:
    """Options that affect preflight checks and copy verification."""

    verify: VerifyMode = VerifyMode.HASH
    reserve_bytes: int = 0


@dataclass(frozen=True, slots=True)
class MovePlan:
    """Read-only result of scanning a source and destination pair.

    Attributes:
        source: Absolute source root.
        destination: Absolute destination root.
        entries: Every source entry in deterministic path order.
        issues: Blocking findings. An empty tuple means the plan is ready.
        source_device: Device identifier of the source root.
        destination_device: Device identifier of the destination root.
        free_bytes: Free space reported for the destination filesystem.
        total_bytes: Sum of regular-file sizes in the source.
        cross_device_bytes: Bytes that must be copied across filesystems.
        merged_directories: Destination directories that already exist.
        new_directories: Destination directories that must be created.
        options: Effective move options.
    """

    source: Path
    destination: Path
    entries: tuple[Entry, ...]
    issues: tuple[Issue, ...]
    source_device: int
    destination_device: int
    free_bytes: int
    total_bytes: int
    cross_device_bytes: int
    merged_directories: tuple[Path, ...]
    new_directories: tuple[Path, ...]
    options: MoveOptions

    @property
    def ready(self) -> bool:
        """Return whether the plan has no blocking issues."""
        return not self.issues

    @property
    def same_device(self) -> bool:
        """Return whether source and destination share one filesystem."""
        return self.source_device == self.destination_device

    @property
    def files(self) -> tuple[Entry, ...]:
        """Return every non-directory entry."""
        return tuple(entry for entry in self.entries if entry.kind is not EntryKind.DIRECTORY)

    @property
    def directories(self) -> tuple[Entry, ...]:
        """Return every directory entry in depth-first order."""
        return tuple(entry for entry in self.entries if entry.kind is EntryKind.DIRECTORY)


@dataclass(frozen=True, slots=True)
class MoveResult:
    """Counts and warnings reported after applying or reverting a run.

    Attributes:
        entries_moved: Files and symlinks moved in this run.
        entries_copied: Cross-device entries copied in this run.
        symlinks_moved: Symlinks moved in this run.
        directories_created: Destination directories created in this run.
        source_directories_removed: Empty source directories removed.
        remaining_source_directories: Source directories still containing entries.
        bytes_moved: Bytes moved in this run.
        warnings: Non-fatal metadata or cleanup warnings.
        entries_reverted: Entries restored by a revert.
        destination_directories_removed: Empty destination directories removed by a revert.
    """

    entries_moved: int
    entries_copied: int
    symlinks_moved: int
    directories_created: int
    source_directories_removed: int
    remaining_source_directories: tuple[Path, ...]
    bytes_moved: int
    warnings: tuple[str, ...] = ()
    entries_reverted: int = 0
    destination_directories_removed: int = 0


def collision_key(relative: Path) -> str:
    """Return a case- and normalization-insensitive key for a relative path.

    Args:
        relative: Path relative to a root.

    Returns:
        Slash-joined NFC-normalized, case-folded components.
    """
    return "/".join(unicodedata.normalize("NFC", part).casefold() for part in relative.parts)
