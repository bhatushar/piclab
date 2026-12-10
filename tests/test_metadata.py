from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from piclab.digikam.metadata.service import MetadataService
from piclab.digikam.models import BaseTag
from piclab.digikam.schema import DateSource, ImageStatus

if TYPE_CHECKING:
    from .conftest import RepositoryDatabase


def make_service(database: RepositoryDatabase) -> MetadataService:
    return MetadataService(database)


def test_get_item_aggregates_metadata(
    repository_db: RepositoryDatabase, library_root: Path
) -> None:
    metadata = make_service(repository_db).get_item(1)

    assert metadata is not None
    assert metadata.item.id == 1
    assert metadata.path == library_root / "photo.jpg"
    assert metadata.date is not None
    assert metadata.date.source is DateSource.CREATION
    assert [tag.id for tag in metadata.tags] == [5]
    assert metadata.gps is not None
    assert metadata.text.title == "title"
    assert metadata.text.description == "desc"
    assert metadata.text.headline == "headline"


def test_get_item_includes_trashed_items(repository_db: RepositoryDatabase) -> None:
    metadata = make_service(repository_db).get_item(3)

    assert metadata is not None
    assert metadata.item.status is ImageStatus.TRASHED
    assert metadata.path is None
    assert [tag.id for tag in metadata.tags] == [6]
    assert metadata.gps is None


def test_get_item_missing(repository_db: RepositoryDatabase) -> None:
    assert make_service(repository_db).get_item(999) is None


def test_get_item_can_include_internal_tags(repository_db: RepositoryDatabase) -> None:
    metadata = make_service(repository_db).get_item(1, include_internal=True)

    assert metadata is not None
    assert [tag.id for tag in metadata.tags] == [10, 11, 5]


def test_get_item_can_select_language(repository_db: RepositoryDatabase) -> None:
    metadata = make_service(repository_db).get_item(2, language="fr")

    assert metadata is not None
    assert metadata.text.description == "bonjour"


def test_get_item_by_path(repository_db: RepositoryDatabase, library_root: Path) -> None:
    service = make_service(repository_db)

    metadata = service.get_item_by_path(library_root / "trips" / "Goa" / "clip.mp4")

    assert metadata is not None
    assert metadata.item.id == 2
    assert service.get_item_by_path(library_root / "missing.jpg") is None


def test_date_delegation(repository_db: RepositoryDatabase) -> None:
    service = make_service(repository_db)

    info = service.get_datetime_info(1)
    assert info is not None
    assert info.source is DateSource.CREATION
    assert service.get_datetime(1) is not None
    assert set(service.get_datetimes([1, 2])) == {1, 2}
    assert service.get_datetime_infos([1, 2])[1] is not None


def test_tag_delegation(repository_db: RepositoryDatabase) -> None:
    service = make_service(repository_db)

    assert [tag.id for tag in service.get_tags(1)] == [5]
    assert [tag.id for tag in service.get_tags_bulk([1, 2])[2]] == [5]
    assert [node.tag.id for node in service.get_tags_nested(1)] == [4]
    assert [node.tag.id for node in service.get_tags_nested_bulk([1, 2])[1]] == [4]
    assert service.get_tags_base(1) == [BaseTag(id=5, name="Tushar Bhatt")]
    assert service.get_tags_base_bulk([1, 2])[2] == [BaseTag(id=5, name="Tushar Bhatt")]


def test_gps_and_text_delegation(repository_db: RepositoryDatabase) -> None:
    service = make_service(repository_db)

    assert service.get_gps(1) is not None
    assert service.get_gps_bulk([1, 2])[2] is None
    assert service.get_text(1).description == "desc"
    assert service.get_text_bulk([1, 2])[2].description == "hello"
    assert service.get_title(1) == "title"
    assert service.get_description(1) == "desc"
    assert service.get_comment(1) == "desc"
    assert service.get_headline(1) == "headline"


def test_path_helpers(repository_db: RepositoryDatabase, library_root: Path) -> None:
    service = make_service(repository_db)

    assert service.find_item_id(library_root / "photo.jpg") == 1
    assert service.find_item_id(library_root / "missing.jpg") is None
    assert service.resolve_path(1) == library_root / "photo.jpg"
    assert service.resolve_path(3) is None
    assert service.resolve_path(999) is None
