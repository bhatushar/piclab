from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import select

from piclab.config import load_config
from piclab.digikam import (
    DatabaseNotFoundError,
    DigiKamDatabase,
    UnsupportedSchemaError,
)


def write_config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "piclab.toml"
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _clear_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PICLAB_DIGIKAM_DB", raising=False)
    monkeypatch.delenv("PICLAB_CONFIG", raising=False)


def test_open_exposes_schema_and_services(
    db_path: Path,
    library_root: Path,
) -> None:
    with DigiKamDatabase(db_path) as db:
        assert db.path == db_path.resolve()
        assert db.db_version == 17
        assert db.tables.images is not None
        assert db.items.get(1) is not None
        assert db.metadata.get_title(1) == "title"
        assert [root.id for root in db.albums.list_roots()] == [1]
        root = db.albums.get_root(1)
        assert root is not None
        assert db.paths.root_path(root) == library_root.resolve()


def test_connection_is_reused(db_path: Path) -> None:
    with DigiKamDatabase(db_path) as db:
        assert db.connection is db.connection


def test_reconnect_after_close(db_path: Path) -> None:
    db = DigiKamDatabase(db_path)
    first = db.connection
    db.close()

    assert first.closed
    assert db.metadata.get_title(1) == "title"
    db.close()


def test_close_is_idempotent(db_path: Path) -> None:
    db = DigiKamDatabase(db_path)
    db.close()
    db.close()


def test_context_manager_does_not_swallow_exceptions(db_path: Path) -> None:
    with pytest.raises(RuntimeError, match="boom"), DigiKamDatabase(db_path):
        raise RuntimeError("boom")


def test_missing_database_raises(tmp_path: Path) -> None:
    with pytest.raises(DatabaseNotFoundError):
        DigiKamDatabase(tmp_path / "missing.db")


def test_root_overrides_by_label(db_path: Path, tmp_path: Path) -> None:
    override = tmp_path / "relocated"
    with DigiKamDatabase(db_path, root_overrides={"workspace": override}) as db:
        root = db.albums.get_root(1)
        assert root is not None
        assert db.paths.root_path(root) == override


def test_execute_and_fetch_helpers(db_path: Path) -> None:
    with DigiKamDatabase(db_path) as db:
        images = db.tables.images
        statement = select(images.c.id).order_by(images.c.id)

        rows = db.fetch_all(statement)
        assert [row[0] for row in rows] == [1, 2, 3, 4, 5]

        one = db.fetch_one(statement)
        assert one is not None
        assert one[0] == 1

        scalar = cast("object", db.fetch_scalar(select(images.c.name).where(images.c.id == 4)))
        assert scalar == "aware.jpg"

        mappings = db.fetch_mappings(statement)
        assert mappings[0]["id"] == 1

        result = db.execute(statement)
        assert result.scalars().first() == 1


def test_from_config_path(db_path: Path, tmp_path: Path) -> None:
    config_path = write_config(
        tmp_path,
        '[digikam]\ndatabase = "digikam4.db"\n',
    )

    with DigiKamDatabase.from_config(config_path=config_path) as db:
        assert db.path == db_path.resolve()
        assert db.db_version == 17


def test_from_config_root_overrides(db_path: Path, tmp_path: Path) -> None:
    config_path = write_config(
        tmp_path,
        ('[digikam]\ndatabase = "digikam4.db"\n[digikam.album_roots]\nworkspace = "relocated"\n'),
    )

    with DigiKamDatabase.from_config(config_path=config_path) as db:
        root = db.albums.get_root(1)
        assert root is not None
        assert db.paths.root_path(root) == tmp_path / "relocated"


def test_explicit_root_overrides_win(db_path: Path, tmp_path: Path) -> None:
    config_path = write_config(
        tmp_path,
        ('[digikam]\ndatabase = "digikam4.db"\n[digikam.album_roots]\nworkspace = "from-config"\n'),
    )
    explicit = tmp_path / "explicit"

    with DigiKamDatabase.from_config(
        config_path=config_path,
        root_overrides={"workspace": explicit},
    ) as db:
        root = db.albums.get_root(1)
        assert root is not None
        assert db.paths.root_path(root) == explicit


def test_from_config_rejects_two_sources(db_path: Path, tmp_path: Path) -> None:
    config = write_config(
        tmp_path,
        '[digikam]\ndatabase = "digikam4.db"\n',
    )

    with pytest.raises(ValueError, match="either"):
        DigiKamDatabase.from_config(
            config=load_config(config),
            config_path=config,
        )


def test_newer_schema_is_rejected(db_path: Path) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute("UPDATE Settings SET value = '18' WHERE keyword = 'DBVersion'")

    with pytest.raises(UnsupportedSchemaError):
        DigiKamDatabase(db_path)


def test_newer_schema_can_be_allowed(db_path: Path) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute("UPDATE Settings SET value = '18' WHERE keyword = 'DBVersion'")

    with DigiKamDatabase(db_path, strict_version=False) as db:
        assert db.db_version == 18
