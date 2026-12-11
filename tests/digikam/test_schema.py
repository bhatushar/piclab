from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import pytest

from piclab.digikam.errors import InvalidDatabaseError, UnsupportedSchemaError
from piclab.digikam.schema import (
    REQUIRED_TABLES,
    read_db_version,
    reflect_tables,
    validate_db_version,
)
from piclab.sqlite import create_readonly_sqlite_engine


def build_database(
    path: Path,
    *,
    version: str | None = "17",
    omit: set[str] | None = None,
) -> None:
    omitted = omit or set()
    with sqlite3.connect(path) as connection:
        for table in REQUIRED_TABLES:
            if table in omitted:
                continue
            if table == "Settings":
                connection.execute(
                    "CREATE TABLE Settings (keyword TEXT NOT NULL UNIQUE, value TEXT)"
                )
            else:
                connection.execute(f'CREATE TABLE "{table}" (id INTEGER PRIMARY KEY)')
        if version is not None and "Settings" not in omitted:
            connection.execute(
                "INSERT INTO Settings (keyword, value) VALUES ('DBVersion', ?)",
                (version,),
            )


def test_reflects_required_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    build_database(db_path)
    engine = create_readonly_sqlite_engine(db_path)
    try:
        tables = reflect_tables(engine)
        assert set(REQUIRED_TABLES) <= set(tables.metadata.tables)
        assert tables.images.name == "Images"
    finally:
        engine.dispose()


def test_missing_required_table_raises_invalid_database(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    build_database(db_path, omit={"TagsTree"})
    engine = create_readonly_sqlite_engine(db_path)
    try:
        with pytest.raises(InvalidDatabaseError, match="TagsTree"):
            reflect_tables(engine)
    finally:
        engine.dispose()


def test_non_database_file_raises_invalid_database(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    db_path.write_text("not a sqlite database", encoding="utf-8")
    engine = create_readonly_sqlite_engine(db_path)
    try:
        with pytest.raises(InvalidDatabaseError):
            reflect_tables(engine)
    finally:
        engine.dispose()


def test_read_db_version(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    build_database(db_path, version="17")
    engine = create_readonly_sqlite_engine(db_path)
    try:
        with engine.connect() as connection:
            tables = reflect_tables(engine)
            assert read_db_version(connection, tables) == 17
    finally:
        engine.dispose()


def test_missing_db_version_raises_invalid_database(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    build_database(db_path, version=None)
    engine = create_readonly_sqlite_engine(db_path)
    try:
        with engine.connect() as connection:
            tables = reflect_tables(engine)
            with pytest.raises(InvalidDatabaseError, match="missing"):
                read_db_version(connection, tables)
    finally:
        engine.dispose()


def test_invalid_db_version_raises_invalid_database(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    build_database(db_path, version="not-a-number")
    engine = create_readonly_sqlite_engine(db_path)
    try:
        with engine.connect() as connection:
            tables = reflect_tables(engine)
            with pytest.raises(InvalidDatabaseError, match="Invalid"):
                read_db_version(connection, tables)
    finally:
        engine.dispose()


def test_validate_newer_version_rejects_by_default() -> None:
    with pytest.raises(UnsupportedSchemaError, match="18"):
        validate_db_version(18)


def test_validate_newer_version_can_warn_instead(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        validate_db_version(18, strict=False)

    assert "newer" in caplog.text


def test_validate_older_version_logs_info(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        validate_db_version(16)

    assert "older" in caplog.text


def test_validate_current_version() -> None:
    validate_db_version(17)
