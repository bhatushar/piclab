from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from piclab.digikam.errors import AmbiguousPathError
from piclab.digikam.repositories.albums import AlbumsRepository

if TYPE_CHECKING:
    from .conftest import RepositoryDatabase


def test_list_roots(repository_db: RepositoryDatabase, library_root: Path) -> None:
    roots = AlbumsRepository(repository_db).list_roots()

    assert [root.id for root in roots] == [1]
    assert roots[0].label == "workspace"
    assert roots[0].specific_path == str(library_root)


def test_get_root(repository_db: RepositoryDatabase) -> None:
    repository = AlbumsRepository(repository_db)

    assert repository.get_root(1) is not None
    assert repository.get_root(999) is None


def test_list_albums(repository_db: RepositoryDatabase) -> None:
    repository = AlbumsRepository(repository_db)

    albums = repository.list_albums()

    assert [album.id for album in albums] == [1, 2]
    assert [album.relative_path for album in albums] == ["/", "/trips/Goa"]
    assert repository.list_albums(root_id=1) == albums
    assert repository.list_albums(root_id=999) == []


def test_get_album(repository_db: RepositoryDatabase) -> None:
    repository = AlbumsRepository(repository_db)

    album = repository.get_album(2)

    assert album is not None
    assert album.relative_path == "/trips/Goa"
    assert repository.get_album(999) is None


def test_find_album_by_normalized_relative_path(repository_db: RepositoryDatabase) -> None:
    repository = AlbumsRepository(repository_db)

    assert repository.find_by_root_and_relative(1, "/") is not None
    assert repository.find_by_root_and_relative(1, "trips/Goa") is not None
    assert repository.find_by_root_and_relative(1, "/trips/Goa/") is not None
    assert repository.find_by_root_and_relative(1, "/missing") is None
    assert repository.find_by_root_and_relative(999, "/") is None


def test_find_album_case_insensitivity_is_opt_in(repository_db: RepositoryDatabase) -> None:
    repository = AlbumsRepository(repository_db)

    assert repository.find_by_root_and_relative(1, "/TRIPS/GOA") is None

    album = repository.find_by_root_and_relative(
        1,
        "/TRIPS/GOA",
        case_sensitive=False,
    )

    assert album is not None
    assert album.id == 2


def test_find_album_reports_case_insensitive_ambiguity(
    db_path: Path,
    open_repository: Callable[[], RepositoryDatabase],
) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO Albums (id, albumRoot, relativePath) VALUES (3, 1, '/Trips/Goa')"
        )

    repository = AlbumsRepository(open_repository())

    with pytest.raises(AmbiguousPathError):
        repository.find_by_root_and_relative(
            1,
            "/trips/goa",
            case_sensitive=False,
        )
