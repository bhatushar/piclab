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
    """Parse a stored/raw value without dropping an offset."""
    if value is None or isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def to_album_root(row: Mapping[str, Any]) -> AlbumRoot:
    return AlbumRoot(
        id=row["id"],
        label=row["label"],
        status=row["status"],
        type=row["type"],
        identifier=row["identifier"],
        specific_path=row["specificPath"],
        case_sensitivity=row["caseSensitivity"],
    )


def to_album(row: Mapping[str, Any]) -> Album:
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


def to_media_item(row: Mapping[str, Any]) -> MediaItem:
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


def to_tag(row: Mapping[str, Any]) -> Tag:
    return Tag(
        id=row["id"],
        parent_id=row["pid"],
        name=row["name"],
        icon=row["icon"],
        icon_kde=row["iconkde"],
    )


def to_gps_point(row: Mapping[str, Any]) -> GpsPoint | None:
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
