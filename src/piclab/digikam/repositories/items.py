from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from ..errors import AmbiguousPathError
from ..mapping import to_media_item
from ..models import Album, AlbumRoot, MediaItem
from ..schema import ImageStatus, ItemCategory
from ._chunks import chunked

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

    from ..paths import PathResolver
    from ._protocol import DatabaseLike
    from .albums import AlbumsRepository

_ORDERABLE_COLUMNS = {
    "id",
    "name",
    "modificationDate",
    "fileSize",
    "manualOrder",
}


class ItemsRepository:
    def __init__(
        self,
        db: DatabaseLike,
        albums: AlbumsRepository,
        paths: PathResolver,
    ) -> None:
        self._db = db
        self._albums = albums
        self._paths = paths

    def get(self, item_id: int) -> MediaItem | None:
        table = self._db.tables.images
        row = (
            self._db.connection.execute(select(table).where(table.c.id == item_id))
            .mappings()
            .first()
        )
        return self._with_path(to_media_item(row)) if row else None

    def get_many(self, item_ids: Iterable[int]) -> list[MediaItem]:
        ids = list(dict.fromkeys(item_ids))
        if not ids:
            return []
        table = self._db.tables.images
        by_id: dict[int, MediaItem] = {}
        for chunk in chunked(ids, 900):
            rows = (
                self._db.connection.execute(select(table).where(table.c.id.in_(chunk)))
                .mappings()
                .all()
            )
            for row in rows:
                item = to_media_item(row)
                by_id[item.id] = item
        ordered = [by_id[item_id] for item_id in ids if item_id in by_id]
        return self._with_paths(ordered)

    def find(
        self,
        *,
        album_id: int | None = None,
        name: str | None = None,
        status: ImageStatus | None = ImageStatus.VISIBLE,
        category: ItemCategory | None = None,
        limit: int | None = None,
        offset: int = 0,
        order_by: tuple[str, ...] = ("name",),
    ) -> list[MediaItem]:
        table = self._db.tables.images
        stmt = self._apply_filters(
            select(table),
            album_id=album_id,
            name=name,
            status=status,
            category=category,
        )
        for column_name in order_by:
            if column_name not in _ORDERABLE_COLUMNS:
                raise ValueError(f"Unsupported order column: {column_name!r}")
            stmt = stmt.order_by(table.c[column_name])
        if limit is not None:
            stmt = stmt.limit(limit)
        if offset:
            stmt = stmt.offset(offset)
        rows = self._db.connection.execute(stmt).mappings().all()
        return self._with_paths([to_media_item(row) for row in rows])

    def iter_all(
        self,
        *,
        status: ImageStatus | None = ImageStatus.VISIBLE,
        batch_size: int = 1000,
    ) -> Iterator[MediaItem]:
        table = self._db.tables.images
        stmt = select(table)
        if status is not None:
            stmt = stmt.where(table.c.status == int(status))
        stmt = stmt.order_by(table.c.id)

        albums = {album.id: album for album in self._albums.list_albums()}
        roots = {root.id: root for root in self._albums.list_roots()}
        result = (
            self._db.connection.execution_options(yield_per=batch_size).execute(stmt).mappings()
        )
        for row in result:
            yield self._resolve_item_path(to_media_item(row), albums, roots)

    def count(
        self,
        *,
        album_id: int | None = None,
        name: str | None = None,
        status: ImageStatus | None = ImageStatus.VISIBLE,
        category: ItemCategory | None = None,
    ) -> int:
        table = self._db.tables.images
        stmt = self._apply_filters(
            select(func.count()).select_from(table),
            album_id=album_id,
            name=name,
            status=status,
            category=category,
        )
        return int(self._db.connection.execute(stmt).scalar_one())

    def find_by_hash(
        self,
        unique_hash: str,
        *,
        status: ImageStatus | None = ImageStatus.VISIBLE,
    ) -> MediaItem | None:
        table = self._db.tables.images
        stmt = select(table).where(table.c.uniqueHash == unique_hash)
        if status is not None:
            stmt = stmt.where(table.c.status == int(status))
        row = self._db.connection.execute(stmt).mappings().first()
        return self._with_path(to_media_item(row)) if row else None

    def find_by_path(
        self,
        path: str | Path,
        *,
        status: ImageStatus | None = ImageStatus.VISIBLE,
        case_sensitive: bool = True,
        resolve_symlinks: bool = False,
    ) -> MediaItem | None:
        match = self._paths.match(
            path,
            case_sensitive=case_sensitive,
            resolve_symlinks=resolve_symlinks,
        )
        if match is None:
            return None

        album = self._albums.find_by_root_and_relative(
            match.root.id,
            match.album_relative_path,
            case_sensitive=case_sensitive,
        )
        if album is None:
            return None

        table = self._db.tables.images
        stmt = select(table).where(table.c.album == album.id)
        if status is not None:
            stmt = stmt.where(table.c.status == int(status))
        if case_sensitive:
            stmt = stmt.where(table.c.name == match.item_name)
        else:
            stmt = stmt.where(func.lower(table.c.name) == match.item_name.lower())

        rows = self._db.connection.execute(stmt).mappings().all()
        if not rows and not case_sensitive:
            fallback = select(table).where(table.c.album == album.id)
            if status is not None:
                fallback = fallback.where(table.c.status == int(status))
            all_rows = self._db.connection.execute(fallback).mappings().all()
            target = match.item_name.casefold()
            rows = [row for row in all_rows if str(row["name"]).casefold() == target]

        if len(rows) > 1:
            raise AmbiguousPathError(f"Path {match.absolute_path} matches multiple items")
        if not rows:
            return None

        item = to_media_item(rows[0])
        resolved = self._paths.item_path(item, album, match.root)
        return replace(item, path=resolved or match.absolute_path)

    def _apply_filters(
        self,
        stmt: Any,
        *,
        album_id: int | None,
        name: str | None,
        status: ImageStatus | None,
        category: ItemCategory | None,
    ) -> Any:
        table = self._db.tables.images
        if album_id is not None:
            stmt = stmt.where(table.c.album == album_id)
        if name is not None:
            stmt = stmt.where(table.c.name == name)
        if status is not None:
            stmt = stmt.where(table.c.status == int(status))
        if category is not None:
            stmt = stmt.where(table.c.category == int(category))
        return stmt

    def _with_path(self, item: MediaItem) -> MediaItem:
        albums = {album.id: album for album in self._albums.list_albums()}
        roots = {root.id: root for root in self._albums.list_roots()}
        return self._resolve_item_path(item, albums, roots)

    def _with_paths(self, items: list[MediaItem]) -> list[MediaItem]:
        if not items:
            return []
        albums = {album.id: album for album in self._albums.list_albums()}
        roots = {root.id: root for root in self._albums.list_roots()}
        return [self._resolve_item_path(item, albums, roots) for item in items]

    def _resolve_item_path(
        self,
        item: MediaItem,
        albums: dict[int, Album],
        roots: dict[int, AlbumRoot],
    ) -> MediaItem:
        album = albums.get(item.album_id) if item.album_id is not None else None
        root = roots.get(album.album_root_id) if album is not None else None
        return replace(item, path=self._paths.item_path(item, album, root))
