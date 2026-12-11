from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from piclab.digikam import DigiKamDatabase
from piclab.digikam.models import MediaItem
from piclab.digikam.schema import ImageStatus, ItemCategory
from piclab.organize.discovery import discover
from piclab.organize.errors import AmbiguousMetadataError, MetadataNotFoundError
from piclab.organize.metadata import DatabasePathIndex, resolve_metadata
from piclab.organize.models import AssetUnit, UnitMetadata

from .factories import OrganizerFixture, write_file


def prepare_unit(fixture: OrganizerFixture, name: str = "capture.jpg") -> AssetUnit:
    write_file(fixture.root, name)
    result = discover(fixture.root)
    assert len(result.units) == 1
    return result.units[0]


def resolve(fixture: OrganizerFixture, db: DigiKamDatabase) -> dict[AssetUnit, UnitMetadata | None]:
    result = discover(fixture.root)
    return resolve_metadata(db, fixture.root, result.units)


def media_item(item_id: int, path: Path) -> MediaItem:
    return MediaItem(
        id=item_id,
        album_id=1,
        name=path.name,
        status=ImageStatus.VISIBLE,
        category=ItemCategory.IMAGE,
        modification_date=None,
        file_size=1,
        unique_hash=None,
        manual_order=None,
        path=path,
    )


def test_path_index_prefers_exact_match(organizer: OrganizerFixture) -> None:
    write_file(organizer.root, "capture.jpg")
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12")

    with DigiKamDatabase(organizer.db_path) as db:
        index = DatabasePathIndex.from_database(db, organizer.root)
        item = index.find(organizer.root / "capture.jpg")

    assert item is not None
    assert item.id == 1


def test_path_index_casefold_fallback(organizer: OrganizerFixture) -> None:
    write_file(organizer.root, "capture.jpg")
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "Capture.JPG", creation_date="2026-12-10T16:30:12")

    with DigiKamDatabase(organizer.db_path) as db:
        index = DatabasePathIndex.from_database(db, organizer.root)
        item = index.find(organizer.root / "capture.jpg")

    assert item is not None
    assert item.id == 1


def test_duplicate_exact_paths_are_rejected(workspace: Path) -> None:
    path = workspace / "capture.jpg"

    with pytest.raises(AmbiguousMetadataError):
        DatabasePathIndex([media_item(1, path), media_item(2, path)])


def test_ambiguous_casefold_fallback_is_rejected(organizer: OrganizerFixture) -> None:
    organizer.add_root()
    organizer.add_album(1, "/one")
    organizer.add_album(2, "/ONE")
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12")
    organizer.add_item(2, 2, "capture.jpg", creation_date="2026-12-10T16:30:12")

    with DigiKamDatabase(organizer.db_path) as db:
        index = DatabasePathIndex.from_database(db, organizer.root)
        with pytest.raises(AmbiguousMetadataError):
            index.find(organizer.root / "One" / "CAPTURE.JPG")


def test_creation_date_is_preferred(organizer: OrganizerFixture) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(
        1,
        1,
        "capture.jpg",
        creation_date="2026-12-10T16:30:12.500",
        digitization_date="2026-12-11T00:00:00",
        modification_date="2026-12-12T00:00:00",
    )

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)[unit]

    assert metadata is not None
    assert metadata.timestamp == datetime(2026, 12, 10, 16, 30, 12, 500_000)


def test_digitization_date_fallback(organizer: OrganizerFixture) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(
        1,
        1,
        "capture.jpg",
        digitization_date="2026-12-10T16:30:12",
        modification_date="2026-12-12T00:00:00",
    )

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)[unit]

    assert metadata is not None
    assert metadata.timestamp == datetime(2026, 12, 10, 16, 30, 12)


def test_modification_date_fallback(organizer: OrganizerFixture) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(
        1,
        1,
        "capture.jpg",
        modification_date="2026-12-10T16:30:12",
    )

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)[unit]

    assert metadata is not None
    assert metadata.timestamp == datetime(2026, 12, 10, 16, 30, 12)


def test_wall_time_offset_is_preserved(organizer: OrganizerFixture) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12+05:30")

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)[unit]

    assert metadata is not None
    assert metadata.timestamp.hour == 16
    assert metadata.timestamp.utcoffset() is not None


@pytest.mark.parametrize("parent_id", [0, 10])
def test_any_leaf_collection_tag_marks_a_collection(
    organizer: OrganizerFixture,
    parent_id: int,
) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12")
    if parent_id:
        organizer.add_tag(parent_id, "Misc")
    organizer.add_tag(11, "Collection", parent_id=parent_id)
    organizer.assign_tag(1, 11)

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)[unit]

    assert metadata is not None
    assert metadata.is_collection


def test_flat_labels_and_album_priority(organizer: OrganizerFixture) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12")

    organizer.add_tag(100, "Album")
    organizer.add_tag(101, "Trip", parent_id=100)
    organizer.add_tag(102, "Goa", parent_id=101)
    organizer.add_tag(200, "Event")
    organizer.add_tag(201, "Party", parent_id=200)
    organizer.assign_tag(1, 101)
    organizer.assign_tag(1, 102)
    organizer.assign_tag(1, 201)

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)[unit]

    assert metadata is not None
    assert metadata.album_labels == ("Trip",)
    assert metadata.event_labels == ("Party",)
    assert metadata.label_candidates == ("Trip",)


def test_multiple_album_labels_remain_candidates(organizer: OrganizerFixture) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12")

    organizer.add_tag(100, "Album")
    organizer.add_tag(101, "Zoo", parent_id=100)
    organizer.add_tag(102, "Trip", parent_id=100)
    organizer.assign_tag(1, 101)
    organizer.assign_tag(1, 102)

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)[unit]

    assert metadata is not None
    assert metadata.album_labels == ("Trip", "Zoo")
    assert len(metadata.label_candidates) == 2


def test_timestamp_disagreement_aborts(organizer: OrganizerFixture) -> None:
    write_file(organizer.root, "capture.jpg")
    write_file(organizer.root, "capture.png")
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12")
    organizer.add_item(2, 1, "capture.png", creation_date="2026-12-10T16:30:13")

    with (
        DigiKamDatabase(organizer.db_path) as db,
        pytest.raises(AmbiguousMetadataError, match="capture.png"),
    ):
        resolve(organizer, db)


def test_missing_timestamp_aborts(organizer: OrganizerFixture) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg")

    with DigiKamDatabase(organizer.db_path) as db, pytest.raises(MetadataNotFoundError):
        resolve(organizer, db)
    assert unit.source_stem == "capture"


def test_media_unit_without_database_rows_aborts(organizer: OrganizerFixture) -> None:
    prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()

    with DigiKamDatabase(organizer.db_path) as db, pytest.raises(MetadataNotFoundError):
        resolve(organizer, db)


def test_sidecar_only_unit_resolves_to_none(organizer: OrganizerFixture) -> None:
    write_file(organizer.root, "lost.xmp")
    organizer.add_root()
    organizer.add_album()

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)

    assert list(metadata.values()) == [None]


def test_sidecar_without_database_row_inherits_unit_metadata(
    organizer: OrganizerFixture,
) -> None:
    write_file(organizer.root, "capture.jpg")
    write_file(organizer.root, "capture.xmp")
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12")

    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)

    unit_metadata = next(iter(metadata.values()))
    assert unit_metadata is not None
    assert unit_metadata.item_ids == (1,)
    assert [source.name for source in unit_metadata.missing_members] == ["capture.xmp"]


def test_workspace_outside_known_roots_aborts(
    organizer: OrganizerFixture,
    tmp_path: Path,
) -> None:
    organizer.add_root(path=tmp_path / "elsewhere")

    with (
        DigiKamDatabase(organizer.db_path) as db,
        pytest.raises(MetadataNotFoundError, match="Known roots"),
    ):
        DatabasePathIndex.from_database(db, organizer.root)


def test_metadata_resolution_does_not_read_media_contents(
    organizer: OrganizerFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unit = prepare_unit(organizer)
    organizer.add_root()
    organizer.add_album()
    organizer.add_item(1, 1, "capture.jpg", creation_date="2026-12-10T16:30:12")

    def fail_read(*_args: object, **_kwargs: object) -> bytes:
        raise AssertionError("media contents must not be read")

    monkeypatch.setattr(Path, "read_bytes", fail_read)
    with DigiKamDatabase(organizer.db_path) as db:
        metadata = resolve(organizer, db)[unit]

    assert metadata is not None
