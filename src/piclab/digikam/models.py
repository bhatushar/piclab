from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from pathlib import Path

from .schema import DateSource, ImageStatus, ItemCategory


@dataclass(frozen=True, slots=True)
class AlbumRoot:
    id: int
    label: str | None
    status: int
    type: int
    identifier: str | None
    specific_path: str | None
    case_sensitivity: int | None


@dataclass(frozen=True, slots=True)
class Album:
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
    id: int
    parent_id: int
    name: str
    path: tuple[str, ...] = ()
    icon: int | None = None
    icon_kde: str | None = None
    is_internal: bool = False

    @property
    def display_path(self) -> str:
        return "/".join(self.path)


@dataclass(frozen=True, slots=True)
class TagNode:
    tag: Tag
    children: tuple[TagNode, ...] = ()


@dataclass(frozen=True, slots=True)
class BaseTag:
    id: int
    name: str


@dataclass(frozen=True, slots=True)
class GpsPoint:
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
    title: str | None = None
    description: str | None = None
    headline: str | None = None

    @property
    def comment(self) -> str | None:
        """Alias for ``description`` (digiKam Comment type 1)."""
        return self.description


@dataclass(frozen=True, slots=True)
class DateTimeInfo:
    """The stored wall-clock value and where it came from.

    ``wall_time`` is timezone-aware only if the stored value contained an
    offset. In the observed database it is always naive. This object never
    invents a timezone.
    """

    wall_time: datetime
    source: DateSource
    category: ItemCategory

    @property
    def tzinfo(self) -> tzinfo | None:
        return self.wall_time.tzinfo

    @property
    def is_aware(self) -> bool:
        return self.wall_time.tzinfo is not None and self.wall_time.utcoffset() is not None


@dataclass(frozen=True, slots=True)
class ItemMetadata:
    item: MediaItem
    date: DateTimeInfo | None
    tags: tuple[Tag, ...]
    gps: GpsPoint | None
    text: TextMetadata

    @property
    def path(self) -> Path | None:
        return self.item.path


def tag_sort_key(tag: Tag) -> tuple[tuple[str, ...], int]:
    """Deterministic case-insensitive ordering by full path, then id."""
    return tuple(part.casefold() for part in tag.path), tag.id
