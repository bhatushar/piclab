from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from piclab.digikam.mapping import (
    as_date,
    as_datetime,
    to_album,
    to_album_root,
    to_gps_point,
    to_media_item,
    to_tag,
)
from piclab.digikam.models import (
    DateTimeInfo,
    ItemMetadata,
    MediaItem,
    Tag,
    TextMetadata,
    tag_sort_key,
)
from piclab.digikam.schema import DateSource, ImageStatus, ItemCategory


def test_as_datetime_returns_none_for_empty_values() -> None:
    assert as_datetime(None) is None
    assert as_datetime("") is None
    assert as_datetime("   ") is None


def test_as_datetime_passes_through_datetime() -> None:
    value = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    assert as_datetime(value) is value


def test_as_datetime_parses_stored_value() -> None:
    assert as_datetime("2026-01-02T03:04:05.000") == datetime(2026, 1, 2, 3, 4, 5)


def test_as_datetime_preserves_utc_designator() -> None:
    value = as_datetime("2026-01-02T03:04:05.000Z")

    assert value == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert value is not None
    assert value.utcoffset() == timedelta(0)


def test_as_datetime_preserves_numeric_offset() -> None:
    value = as_datetime("2026-01-02T03:04:05+05:30")

    assert value is not None
    assert value.utcoffset() == timedelta(hours=5, minutes=30)


def test_as_date_handles_supported_values() -> None:
    assert as_date(None) is None
    assert as_date("2026-01-02") == date(2026, 1, 2)
    assert as_date(date(2026, 1, 2)) == date(2026, 1, 2)
    assert as_date(datetime(2026, 1, 2, 3, 4, 5)) == date(2026, 1, 2)


def test_to_album_root_maps_columns() -> None:
    root = to_album_root(
        {
            "id": 1,
            "label": "workspace",
            "status": 0,
            "type": 1,
            "identifier": "volumeid:test",
            "specificPath": "/library",
            "caseSensitivity": 0,
        }
    )

    assert root.id == 1
    assert root.label == "workspace"
    assert root.specific_path == "/library"
    assert root.case_sensitivity == 0


def test_to_album_maps_dates_and_fields() -> None:
    album = to_album(
        {
            "id": 2,
            "albumRoot": 1,
            "relativePath": "/trips/Goa",
            "date": "2026-01-02",
            "caption": "Goa",
            "collection": "personal",
            "icon": 3,
            "modificationDate": "2026-01-02T03:04:05.000Z",
        }
    )

    assert album.id == 2
    assert album.album_root_id == 1
    assert album.relative_path == "/trips/Goa"
    assert album.date == date(2026, 1, 2)
    assert album.caption == "Goa"
    assert album.collection == "personal"
    assert album.icon == 3
    assert album.modification_date == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def test_to_media_item_maps_enums_and_fields() -> None:
    item = to_media_item(
        {
            "id": 3,
            "album": 2,
            "name": "photo.jpg",
            "status": 1,
            "category": 1,
            "modificationDate": "2026-01-02T03:04:05.000",
            "fileSize": 123,
            "uniqueHash": "hash",
            "manualOrder": 4,
        }
    )

    assert item.id == 3
    assert item.album_id == 2
    assert item.name == "photo.jpg"
    assert item.status is ImageStatus.VISIBLE
    assert item.category is ItemCategory.IMAGE
    assert item.modification_date == datetime(2026, 1, 2, 3, 4, 5)
    assert item.file_size == 123
    assert item.unique_hash == "hash"
    assert item.manual_order == 4
    assert item.path is None


@pytest.mark.parametrize(
    ("status", "category"),
    [(99, 1), (1, 99)],
)
def test_to_media_item_rejects_unknown_enum_values(
    status: int,
    category: int,
) -> None:
    row = {
        "id": 1,
        "album": 1,
        "name": "photo.jpg",
        "status": status,
        "category": category,
        "modificationDate": None,
        "fileSize": None,
        "uniqueHash": None,
        "manualOrder": None,
    }

    with pytest.raises(ValueError):
        to_media_item(row)


def test_to_tag_maps_columns() -> None:
    tag = to_tag(
        {
            "id": 5,
            "pid": 4,
            "name": "Tushar Bhatt",
            "icon": None,
            "iconkde": "people",
        }
    )

    assert tag.id == 5
    assert tag.parent_id == 4
    assert tag.name == "Tushar Bhatt"
    assert tag.icon_kde == "people"
    assert tag.path == ()
    assert tag.is_internal is False


def test_to_gps_point_maps_numeric_coordinates() -> None:
    point = to_gps_point(
        {
            "latitudeNumber": 17.448084,
            "longitudeNumber": 78.385616,
            "altitude": 526.0,
            "orientation": None,
            "tilt": None,
            "roll": None,
            "accuracy": None,
            "description": None,
        }
    )

    assert point is not None
    assert point.latitude == pytest.approx(17.448084)
    assert point.longitude == pytest.approx(78.385616)
    assert point.altitude == 526.0


def test_to_gps_point_requires_both_numeric_coordinates() -> None:
    row = {
        "latitudeNumber": None,
        "longitudeNumber": 78.385616,
        "altitude": None,
        "orientation": None,
        "tilt": None,
        "roll": None,
        "accuracy": None,
        "description": None,
    }

    assert to_gps_point(row) is None


def test_text_metadata_comment_is_description_alias() -> None:
    text = TextMetadata(description="caption")

    assert text.comment == "caption"
    assert text.description == "caption"


def test_tag_display_path_and_sort_key() -> None:
    zulu = Tag(id=2, parent_id=0, name="Zulu", path=("Zulu",))
    alpha = Tag(id=1, parent_id=0, name="alpha", path=("alpha",))
    nested = Tag(id=3, parent_id=0, name="Alpha", path=("people", "alpha"))

    assert nested.display_path == "people/alpha"
    assert [tag.id for tag in sorted([zulu, alpha, nested], key=tag_sort_key)] == [
        1,
        3,
        2,
    ]


def test_datetime_info_reports_stored_awareness() -> None:
    naive = DateTimeInfo(
        wall_time=datetime(2026, 1, 2, 3, 4, 5),
        source=DateSource.CREATION,
        category=ItemCategory.IMAGE,
    )
    aware = DateTimeInfo(
        wall_time=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        source=DateSource.CREATION,
        category=ItemCategory.IMAGE,
    )

    assert naive.tzinfo is None
    assert naive.is_aware is False
    assert aware.tzinfo is not None
    assert aware.is_aware is True


def test_item_metadata_exposes_item_path() -> None:
    item = MediaItem(
        id=1,
        album_id=1,
        name="photo.jpg",
        status=ImageStatus.VISIBLE,
        category=ItemCategory.IMAGE,
        modification_date=None,
        file_size=None,
        unique_hash=None,
        manual_order=None,
        path=Path("/library/photo.jpg"),
    )

    metadata = ItemMetadata(
        item=item,
        date=None,
        tags=(),
        gps=None,
        text=TextMetadata(),
    )

    assert metadata.path == Path("/library/photo.jpg")
