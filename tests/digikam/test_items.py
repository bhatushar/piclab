from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from piclab.digikam.errors import AmbiguousPathError
from piclab.digikam.paths import PathResolver
from piclab.digikam.repositories.albums import AlbumsRepository
from piclab.digikam.repositories.items import ItemsRepository
from piclab.digikam.schema import ImageStatus, ItemCategory

if TYPE_CHECKING:
    from .conftest import RepositoryDatabase


def make_items(database: RepositoryDatabase) -> ItemsRepository:
    albums = AlbumsRepository(database)
    paths = PathResolver(albums.list_roots())
    return ItemsRepository(database, albums, paths)


def test_get_item_and_path(repository_db: RepositoryDatabase, library_root: Path) -> None:
    repository = make_items(repository_db)

    item = repository.get(1)

    assert item is not None
    assert item.name == "photo.jpg"
    assert item.status is ImageStatus.VISIBLE
    assert item.category is ItemCategory.IMAGE
    assert item.path == library_root / "photo.jpg"
    assert repository.get(999) is None


def test_get_trashed_item_has_no_path(repository_db: RepositoryDatabase) -> None:
    item = make_items(repository_db).get(3)

    assert item is not None
    assert item.status is ImageStatus.TRASHED
    assert item.path is None


def test_get_many_preserves_request_order_and_deduplicates(
    repository_db: RepositoryDatabase,
) -> None:
    items = make_items(repository_db).get_many([2, 1, 2, 999])

    assert [item.id for item in items] == [2, 1]
    assert items[0].path is not None
    assert items[1].path is not None


def test_get_many_empty(repository_db: RepositoryDatabase) -> None:
    assert make_items(repository_db).get_many([]) == []


def test_find_defaults_to_visible_items(repository_db: RepositoryDatabase) -> None:
    items = make_items(repository_db).find()

    assert [item.id for item in items] == [4, 2, 5, 1]
    assert all(item.status is ImageStatus.VISIBLE for item in items)


def test_find_can_include_every_status(repository_db: RepositoryDatabase) -> None:
    items = make_items(repository_db).find(status=None, order_by=("id",))

    assert [item.id for item in items] == [1, 2, 3, 4, 5]


def test_find_filters(repository_db: RepositoryDatabase) -> None:
    repository = make_items(repository_db)

    assert [item.id for item in repository.find(album_id=2)] == [2]
    assert [item.id for item in repository.find(category=ItemCategory.VIDEO)] == [2]
    assert [item.id for item in repository.find(name="photo.jpg")] == [1]


def test_find_honours_limit_and_offset(repository_db: RepositoryDatabase) -> None:
    items = make_items(repository_db).find(
        status=None,
        order_by=("id",),
        limit=2,
        offset=1,
    )

    assert [item.id for item in items] == [2, 3]


def test_find_rejects_unknown_order_column(repository_db: RepositoryDatabase) -> None:
    with pytest.raises(ValueError, match="Unsupported order column"):
        make_items(repository_db).find(order_by=("unknown",))


def test_count_filters(repository_db: RepositoryDatabase) -> None:
    repository = make_items(repository_db)

    assert repository.count() == 4
    assert repository.count(status=None) == 5
    assert repository.count(album_id=2) == 1
    assert repository.count(category=ItemCategory.VIDEO) == 1


def test_iter_all_defaults_to_visible_items(
    repository_db: RepositoryDatabase,
    library_root: Path,
) -> None:
    items = list(make_items(repository_db).iter_all())

    assert [item.id for item in items] == [1, 2, 4, 5]
    assert items[0].path == library_root / "photo.jpg"
    assert items[1].path == library_root / "trips" / "Goa" / "clip.mp4"


def test_iter_all_can_include_trashed_items(repository_db: RepositoryDatabase) -> None:
    items = list(make_items(repository_db).iter_all(status=None))

    assert [item.id for item in items] == [1, 2, 3, 4, 5]
    assert items[2].path is None


def test_find_by_hash(repository_db: RepositoryDatabase) -> None:
    repository = make_items(repository_db)

    item = repository.find_by_hash("h2")

    assert item is not None
    assert item.id == 2
    assert repository.find_by_hash("h3") is None

    trashed = repository.find_by_hash("h3", status=None)

    assert trashed is not None
    assert trashed.id == 3
    assert repository.find_by_hash("missing") is None


def test_find_by_path(repository_db: RepositoryDatabase, library_root: Path) -> None:
    repository = make_items(repository_db)

    item = repository.find_by_path(library_root / "photo.jpg")

    assert item is not None
    assert item.id == 1
    assert item.path == library_root / "photo.jpg"

    nested = repository.find_by_path(library_root / "trips" / "Goa" / "clip.mp4")

    assert nested is not None
    assert nested.id == 2
    assert nested.path == library_root / "trips" / "Goa" / "clip.mp4"


def test_find_by_path_case_insensitivity_is_opt_in(
    repository_db: RepositoryDatabase,
    library_root: Path,
) -> None:
    repository = make_items(repository_db)
    requested = library_root / "TRIPS" / "GOA" / "CLIP.MP4"

    assert repository.find_by_path(requested) is None

    item = repository.find_by_path(requested, case_sensitive=False)

    assert item is not None
    assert item.id == 2
    assert item.path == library_root / "trips" / "Goa" / "clip.mp4"


def test_find_by_path_returns_none_outside_roots(
    repository_db: RepositoryDatabase,
    tmp_path: Path,
) -> None:
    repository = make_items(repository_db)

    assert repository.find_by_path(tmp_path / "outside.jpg") is None


def test_find_by_path_reports_ambiguous_case_insensitive_match(
    db_path: Path,
    open_repository: Callable[[], RepositoryDatabase],
    library_root: Path,
) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO Images (id, album, name, status, category) "
            + "VALUES (6, 1, 'Photo.JPG', 1, 1)"
        )

    repository = make_items(open_repository())

    with pytest.raises(AmbiguousPathError):
        repository.find_by_path(
            library_root / "PHOTO.JPG",
            case_sensitive=False,
        )
