"""Read GPS coordinates for media items."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, cast

from sqlalchemy import select

from ..mapping import to_gps_point
from ..models import GpsPoint
from ..repositories._chunks import chunked

if TYPE_CHECKING:
    from ..repositories._protocol import DatabaseLike


class GpsService:
    """Look up decimal GPS coordinates and orientation data."""

    _db: DatabaseLike

    def __init__(self, db: DatabaseLike) -> None:
        """Store the database handle.

        Args:
            db: Structural database interface.
        """
        self._db = db

    def get(self, item_id: int) -> GpsPoint | None:
        """Return an item's GPS point, or ``None``."""
        return self.get_bulk([item_id])[item_id]

    def get_bulk(self, item_ids: Iterable[int]) -> dict[int, GpsPoint | None]:
        """Return GPS points for many items.

        Missing rows and rows without numeric coordinates map to ``None``.
        """
        ids = list(dict.fromkeys(item_ids))
        result: dict[int, GpsPoint | None] = {item_id: None for item_id in ids}
        if not ids:
            return result

        table = self._db.tables.image_positions
        for chunk in chunked(ids, 900):
            rows = (
                self._db.connection.execute(select(table).where(table.c.imageid.in_(chunk)))
                .mappings()
                .all()
            )
            for row in rows:
                result[cast("int", row["imageid"])] = to_gps_point(row)
        return result
