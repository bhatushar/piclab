from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy.engine import Connection, Engine

from piclab.digikam.paths import PathResolver
from piclab.digikam.repositories.albums import AlbumsRepository
from piclab.digikam.repositories.items import ItemsRepository
from piclab.digikam.repositories.tags import TagsRepository
from piclab.digikam.schema import Tables, reflect_tables
from piclab.sqlite import create_readonly_sqlite_engine

FIXTURES = Path(__file__).parent.parent / "fixtures"


class RepositoryDatabase:
    path: Path
    engine: Engine
    tables: Tables
    connection: Connection
    albums: AlbumsRepository
    tags: TagsRepository
    paths: PathResolver
    items: ItemsRepository

    def __init__(self, path: Path) -> None:
        self.path = path
        self.engine = create_readonly_sqlite_engine(path)
        self.tables = reflect_tables(self.engine)
        self.connection = self.engine.connect()
        self.albums = AlbumsRepository(self)
        self.tags = TagsRepository(self)
        self.paths = PathResolver(self.albums.list_roots())
        self.items = ItemsRepository(self, self.albums, self.paths)

    def close(self) -> None:
        self.connection.close()
        self.engine.dispose()


@pytest.fixture
def library_root(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    root.mkdir()
    (root / "trips" / "Goa").mkdir(parents=True)
    return root


@pytest.fixture
def db_path(tmp_path: Path, library_root: Path) -> Path:
    path = tmp_path / "digikam4.db"
    sql = (FIXTURES / "digikam_schema.sql").read_text(encoding="utf-8")
    sql = sql.replace("{{ROOT}}", str(library_root))
    with sqlite3.connect(path) as connection:
        connection.executescript(sql)
    return path


@pytest.fixture
def repository_db(db_path: Path) -> Iterator[RepositoryDatabase]:
    database = RepositoryDatabase(db_path)
    try:
        yield database
    finally:
        database.close()


@pytest.fixture
def open_repository(
    db_path: Path,
) -> Iterator[Callable[[], RepositoryDatabase]]:
    opened: list[RepositoryDatabase] = []

    def open_db() -> RepositoryDatabase:
        database = RepositoryDatabase(db_path)
        opened.append(database)
        return database

    try:
        yield open_db
    finally:
        for database in opened:
            database.close()
