"""Convert reflected database rows into library models."""

# pyright: reportAny=false, reportExplicitAny=false
# Reflected SQLite rows are dynamically typed; the model constructors and
# tests provide the runtime safety here.
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from .models import (
    Album,
    AlbumRoot,
    GpsPoint,
    MediaItem,
    Tag,
)
from .schema import ImageStatus, ItemCategory


def as_datetime(value: Any) -> datetime | None:
    """Parse a stored/raw value without dropping an offset.

    SQLite stores digiKam dates as text. Parsing the text directly preserves an
    offset such as ``+05:30``; converting through a SQLite date function could
    lose it.

    Args:
        value: Raw database value, already parsed datetime, or ``None``.

    Returns:
        A datetime, or ``None`` for empty input.
    """
    if value is None or isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        # ``fromisoformat`` accepts +00:00 but not the Z suffix on all versions.
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def as_date(value: Any) -> date | None:
    """Parse a stored/raw value into a date, or return ``None``."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def to_album_root(row: Mapping[Any, Any]) -> AlbumRoot:
    """Convert an ``AlbumRoots`` row to :class:`AlbumRoot`."""
    return AlbumRoot(
        id=row["id"],
        label=row["label"],
        status=row["status"],
        type=row["type"],
        identifier=row["identifier"],
        specific_path=row["specificPath"],
        case_sensitivity=row["caseSensitivity"],
    )


def to_album(row: Mapping[Any, Any]) -> Album:
    """Convert an ``Albums`` row to :class:`Album`."""
    return Album(
        id=row["id"],
        album_root_id=row["albumRoot"],
        relative_path=row["relativePath"],
        date=as_date(row["date"]),
        caption=row["caption"],
        collection=row["collection"],
        icon=row["icon"],
        modification_date=as_datetime(row["modificationDate"]),
    )


def to_media_item(row: Mapping[Any, Any]) -> MediaItem:
    """Convert an ``Images`` row to :class:`MediaItem` without a path."""
    return MediaItem(
        id=row["id"],
        album_id=row["album"],
        name=row["name"],
        status=ImageStatus(row["status"]),
        category=ItemCategory(row["category"]),
        modification_date=as_datetime(row["modificationDate"]),
        file_size=row["fileSize"],
        unique_hash=row["uniqueHash"],
        manual_order=row["manualOrder"],
    )


def to_tag(row: Mapping[Any, Any]) -> Tag:
    """Convert a ``Tags`` row to :class:`Tag` without path information."""
    return Tag(
        id=row["id"],
        parent_id=row["pid"],
        name=row["name"],
        icon=row["icon"],
        icon_kde=row["iconkde"],
    )


def to_gps_point(row: Mapping[Any, Any]) -> GpsPoint | None:
    """Convert an ``ImagePositions`` row to :class:`GpsPoint`.

    Returns ``None`` when either decimal coordinate is missing; text-only
    coordinate fields are not used.
    """
    latitude = row["latitudeNumber"]
    longitude = row["longitudeNumber"]
    if latitude is None or longitude is None:
        return None
    return GpsPoint(
        latitude=float(latitude),
        longitude=float(longitude),
        altitude=row["altitude"],
        orientation=row["orientation"],
        tilt=row["tilt"],
        roll=row["roll"],
        accuracy=row["accuracy"],
        description=row["description"],
    )
