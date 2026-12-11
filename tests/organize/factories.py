"""Helpers for building synthetic organizer workspaces and databases."""

from __future__ import annotations

import sqlite3
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

_CLEAR_TABLES = """
DELETE FROM ImageTags;
DELETE FROM ImagePositions;
DELETE FROM ImageComments;
DELETE FROM ImageInformation;
DELETE FROM Images;
DELETE FROM TagsTree;
DELETE FROM TagProperties;
DELETE FROM Tags;
DELETE FROM Albums;
DELETE FROM AlbumRoots;
"""


class OrganizerFixture:
    """A temporary workspace and an empty digiKam fixture database."""

    root: Path
    db_path: Path
    connection: sqlite3.Connection

    def __init__(self, root: Path, db_path: Path) -> None:
        self.root = root
        self.db_path = db_path
        self.connection = sqlite3.connect(db_path)

    @classmethod
    def create(cls, tmp_path: Path, root: Path) -> OrganizerFixture:
        """Create the fixture database with the sample rows removed."""
        db_path = tmp_path / "digikam4.db"
        sql = (FIXTURES / "digikam_schema.sql").read_text(encoding="utf-8")
        with sqlite3.connect(db_path) as connection:
            connection.executescript(sql.replace("{{ROOT}}", str(root)))
            connection.executescript(_CLEAR_TABLES)
        return cls(root, db_path)

    def close(self) -> None:
        """Close the seeding connection."""
        self.connection.close()

    def add_root(self, root_id: int = 1, path: Path | None = None) -> None:
        """Add an album root pointing at the workspace or another path."""
        self.connection.execute(
            """
            INSERT INTO AlbumRoots
                (id, label, status, type, identifier, specificPath, caseSensitivity)
            VALUES (?, ?, 0, 1, ?, ?, 0)
            """,
            (root_id, "workspace", f"volumeid:{root_id}", str(path or self.root)),
        )
        self.connection.commit()

    def add_album(
        self,
        album_id: int = 1,
        relative_path: str = "/",
        *,
        root_id: int = 1,
    ) -> None:
        """Add an album under a root."""
        self.connection.execute(
            "INSERT INTO Albums (id, albumRoot, relativePath) VALUES (?, ?, ?)",
            (album_id, root_id, relative_path),
        )
        self.connection.commit()

    def add_item(
        self,
        item_id: int,
        album_id: int,
        name: str,
        *,
        creation_date: str | None = None,
        digitization_date: str | None = None,
        modification_date: str | None = None,
        category: int = 1,
        status: int = 1,
    ) -> None:
        """Add a media item, optionally with date information."""
        self.connection.execute(
            """
            INSERT INTO Images
                (id, album, name, status, category, modificationDate, fileSize)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (item_id, album_id, name, status, category, modification_date),
        )
        if creation_date is not None or digitization_date is not None:
            self.connection.execute(
                """
                INSERT INTO ImageInformation (imageid, creationDate, digitizationDate)
                VALUES (?, ?, ?)
                """,
                (item_id, creation_date, digitization_date),
            )
        self.connection.commit()

    def add_tag(self, tag_id: int, name: str, *, parent_id: int = 0) -> None:
        """Add a tag."""
        self.connection.execute(
            "INSERT INTO Tags (id, pid, name) VALUES (?, ?, ?)",
            (tag_id, parent_id, name),
        )
        self.connection.commit()

    def assign_tag(self, item_id: int, tag_id: int) -> None:
        """Assign a tag to an item."""
        self.connection.execute(
            "INSERT INTO ImageTags (imageid, tagid) VALUES (?, ?)",
            (item_id, tag_id),
        )
        self.connection.commit()


def write_file(root: Path, relative: str, data: bytes = b"synthetic") -> Path:
    """Create a file below ``root`` and return its path."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def make_dir(root: Path, relative: str) -> Path:
    """Create a directory below ``root`` and return its path."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    return path
