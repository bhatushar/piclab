"""Frozen data models returned by the digiKam library.

The models intentionally contain no database behaviour. Repositories and
services construct them from reflected rows and pass them to callers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from pathlib import Path

from .schema import DateSource, ImageStatus, ItemCategory


@dataclass(frozen=True, slots=True)
class AlbumRoot:
    """A digiKam album root.

    Attributes:
        id: Root id.
        label: User-visible label, if set.
        status: Root status value from the database.
        type: ``AlbumRootType`` value.
        identifier: Volume identifier, if set.
        specific_path: Configured filesystem path, if set.
        case_sensitivity: Case-sensitivity flag, if set.
    """

    id: int
    label: str | None
    status: int
    type: int
    identifier: str | None
    specific_path: str | None
    case_sensitivity: int | None


@dataclass(frozen=True, slots=True)
class Album:
    """A folder collection under an album root."""

    id: int
    album_root_id: int
    relative_path: str
    date: date | None = None
    caption: str | None = None
    collection: str | None = None
    icon: int | None = None
    modification_date: datetime | None = None


@dataclass(frozen=True, slots=True)
class MediaItem:
    """A row from digiKam's ``Images`` table.

    ``path`` is populated when the item can be resolved through its album and
    root. Trashed items often have no album, so their path is ``None``.
    """

    id: int
    album_id: int | None
    name: str
    status: ImageStatus
    category: ItemCategory
    modification_date: datetime | None
    file_size: int | None
    unique_hash: str | None
    manual_order: int | None
    path: Path | None = None


@dataclass(frozen=True, slots=True)
class Tag:
    """A tag with its parent, full path, and internal flag."""

    id: int
    parent_id: int
    name: str
    path: tuple[str, ...] = ()
    icon: int | None = None
    icon_kde: str | None = None
    is_internal: bool = False

    @property
    def display_path(self) -> str:
        """Return the full path joined with ``/``."""
        return "/".join(self.path)


@dataclass(frozen=True, slots=True)
class TagNode:
    """One node in a tag forest."""

    tag: Tag
    children: tuple[TagNode, ...] = ()


@dataclass(frozen=True, slots=True)
class BaseTag:
    """A tag id and its bare name, without parent or path information."""

    id: int
    name: str


@dataclass(frozen=True, slots=True)
class GpsPoint:
    """Decimal GPS coordinates and optional orientation metadata."""

    latitude: float
    longitude: float
    altitude: float | None = None
    orientation: float | None = None
    tilt: float | None = None
    roll: float | None = None
    accuracy: float | None = None
    description: str | None = None


@dataclass(frozen=True, slots=True)
class TextMetadata:
    """Title, description, and headline for an item."""

    title: str | None = None
    description: str | None = None
    headline: str | None = None

    @property
    def comment(self) -> str | None:
        """Return ``description``; digiKam's Comment type is the caption."""
        return self.description


@dataclass(frozen=True, slots=True)
class DateTimeInfo:
    """The stored wall-clock value and where it came from.

    ``wall_time`` is timezone-aware only if the stored value contained an
    offset. This object never invents a timezone.
    """

    wall_time: datetime
    source: DateSource
    category: ItemCategory

    @property
    def tzinfo(self) -> tzinfo | None:
        """Return the stored timezone, if any."""
        return self.wall_time.tzinfo

    @property
    def is_aware(self) -> bool:
        """Return true only when the value has a real UTC offset."""
        return self.wall_time.tzinfo is not None and self.wall_time.utcoffset() is not None


@dataclass(frozen=True, slots=True)
class ItemMetadata:
    """Aggregated metadata for one item."""

    item: MediaItem
    date: DateTimeInfo | None
    tags: tuple[Tag, ...]
    gps: GpsPoint | None
    text: TextMetadata

    @property
    def path(self) -> Path | None:
        """Return the item's resolved filesystem path, if any."""
        return self.item.path


def tag_sort_key(tag: Tag) -> tuple[tuple[str, ...], int]:
    """Return a deterministic case-insensitive sort key for tags."""
    return tuple(part.casefold() for part in tag.path), tag.id
