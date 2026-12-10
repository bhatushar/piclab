"""Query digiKam album roots and albums."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select

from ..errors import AmbiguousPathError
from ..mapping import to_album, to_album_root
from ..models import Album, AlbumRoot
from ..paths import normalize_album_relative_path

if TYPE_CHECKING:
    from ._protocol import DatabaseLike


class AlbumsRepository:
    """Read album roots and albums from the database."""

    _db: DatabaseLike

    def __init__(self, db: DatabaseLike) -> None:
        """Store the database handle.

        Args:
            db: Structural database interface.
        """
        self._db = db

    def list_roots(self) -> list[AlbumRoot]:
        """Return all album roots ordered by id."""
        table = self._db.tables.album_roots
        rows = self._db.connection.execute(select(table).order_by(table.c.id)).mappings().all()
        return [to_album_root(row) for row in rows]

    def get_root(self, root_id: int) -> AlbumRoot | None:
        """Return one album root, or ``None``."""
        table = self._db.tables.album_roots
        row = (
            self._db.connection.execute(select(table).where(table.c.id == root_id))
            .mappings()
            .first()
        )
        return to_album_root(row) if row else None

    def list_albums(self, *, root_id: int | None = None) -> list[Album]:
        """Return albums, optionally restricted to one root."""
        table = self._db.tables.albums
        stmt = select(table)
        if root_id is not None:
            stmt = stmt.where(table.c.albumRoot == root_id)
        stmt = stmt.order_by(table.c.albumRoot, table.c.relativePath)
        rows = self._db.connection.execute(stmt).mappings().all()
        return [to_album(row) for row in rows]

    def get_album(self, album_id: int) -> Album | None:
        """Return one album, or ``None``."""
        table = self._db.tables.albums
        row = (
            self._db.connection.execute(select(table).where(table.c.id == album_id))
            .mappings()
            .first()
        )
        return to_album(row) if row else None

    def find_by_root_and_relative(
        self,
        root_id: int,
        relative_path: str,
        *,
        case_sensitive: bool = True,
    ) -> Album | None:
        """Find an album by root id and relative path.

        The primary lookup is an exact match. When ``case_sensitive`` is false
        and no exact row exists, the repository scans the root and compares
        case-folded paths. Multiple case-insensitive matches are ambiguous.

        Args:
            root_id: Album root id.
            relative_path: Album path relative to the root.
            case_sensitive: Whether to compare paths case-sensitively.

        Returns:
            The matching album, or ``None``.

        Raises:
            AmbiguousPathError: If multiple albums match case-insensitively.
        """
        table = self._db.tables.albums
        normalized = normalize_album_relative_path(relative_path)
        row = (
            self._db.connection.execute(
                select(table).where(
                    table.c.albumRoot == root_id,
                    table.c.relativePath == normalized,
                )
            )
            .mappings()
            .first()
        )
        if row is not None:
            return to_album(row)

        if case_sensitive:
            return None

        target = normalized.casefold()
        matches = [
            album
            for album in self.list_albums(root_id=root_id)
            if normalize_album_relative_path(album.relative_path).casefold() == target
        ]
        if len(matches) > 1:
            raise AmbiguousPathError(f"Album path {normalized!r} is ambiguous under root {root_id}")
        return matches[0] if matches else None
