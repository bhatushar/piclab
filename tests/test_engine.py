from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from piclab.sqlite import create_readonly_sqlite_engine


def create_database(path: Path) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute("INSERT INTO items VALUES (1, 'photo.jpg')")
        connection.commit()


def test_reads_existing_database(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    create_database(db_path)

    engine = create_readonly_sqlite_engine(db_path)
    try:
        with engine.connect() as connection:
            value = cast("object", connection.execute(text("SELECT name FROM items")).scalar_one())
        assert isinstance(value, str)
        assert value == "photo.jpg"
    finally:
        engine.dispose()


def test_writes_are_rejected(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    create_database(db_path)

    engine = create_readonly_sqlite_engine(db_path)
    try:
        with engine.connect() as connection:
            with pytest.raises(OperationalError):
                connection.execute(text("INSERT INTO items VALUES (2, 'other.jpg')"))
            with pytest.raises(OperationalError):
                connection.execute(text("CREATE TABLE forbidden (id INTEGER)"))
    finally:
        engine.dispose()


def test_missing_database_raises_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        create_readonly_sqlite_engine(tmp_path / "absent.db")


def test_reads_wal_database_with_open_writer(tmp_path: Path) -> None:
    db_path = tmp_path / "digikam4.db"
    writer = sqlite3.connect(db_path)
    try:
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        writer.execute("INSERT INTO items VALUES (1, 'photo.jpg')")
        writer.commit()

        engine = create_readonly_sqlite_engine(db_path)
        try:
            with engine.connect() as connection:
                value = cast(
                    "object", connection.execute(text("SELECT name FROM items")).scalar_one()
                )
            assert isinstance(value, str)
            assert value == "photo.jpg"
        finally:
            engine.dispose()
    finally:
        writer.close()
