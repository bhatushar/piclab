"""Query digiKam tags, tag assignments, and items carrying a tag."""

# pyright: reportAny=false, reportExplicitAny=false
# Reflected SQLite rows are dynamically typed.
from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from sqlalchemy import select

from ..mapping import to_tag
from ..models import Tag, TagNode
from ..schema import INTERNAL_TAG_PROPERTY, ImageStatus
from ._chunks import chunked
from .tags_index import TagIndex

if TYPE_CHECKING:
    from ._protocol import DatabaseLike


class TagsRepository:
    """Read tags and their assignments."""

    _db: DatabaseLike

    def __init__(self, db: DatabaseLike) -> None:
        """Store the database handle.

        Args:
            db: Structural database interface.
        """
        self._db = db

    def index(self) -> TagIndex:
        """Build a fresh tag index.

        digiKam may write while we are reading, so the index is intentionally
        rebuilt per operation instead of cached across calls.

        Returns:
            A tag index with paths and internal flags computed.
        """
        tags_table = self._db.tables.tags
        properties = self._db.tables.tag_properties
        rows = (
            self._db.connection.execute(select(tags_table).order_by(tags_table.c.id))
            .mappings()
            .all()
        )
        # TagProperties marks internal tags; TagIndex expands the flag to all
        # descendants.
        internal_ids = {
            int(row[0])
            for row in self._db.connection.execute(
                select(properties.c.tagid).where(properties.c.property == INTERNAL_TAG_PROPERTY)
            )
            if row[0] is not None
        }
        return TagIndex((to_tag(row) for row in rows), internal_ids=internal_ids)

    def list_tags(self, *, include_internal: bool = False) -> list[Tag]:
        """Return all tags as flat objects, excluding internal tags by default."""
        return self.index().all(include_internal=include_internal)

    def tree(self, *, include_internal: bool = False) -> tuple[TagNode, ...]:
        """Return the full tag forest, excluding internal tags by default."""
        return self.index().tree(include_internal=include_internal)

    def get_tag(self, tag_id: int) -> Tag | None:
        """Return one tag with its path, or ``None``."""
        return self.index().get(tag_id)

    def tag_path(self, tag_id: int) -> tuple[str, ...] | None:
        """Return a tag's full path, or ``None`` if it does not exist."""
        return self.index().path(tag_id)

    def find_tags(
        self,
        text: str,
        *,
        exact: bool = False,
        include_internal: bool = False,
    ) -> list[Tag]:
        """Find tags whose name contains ``text``, case-insensitively.

        Args:
            text: Search text.
            exact: Match the whole name instead of a substring.
            include_internal: Include internal digiKam tags.

        Returns:
            Matching tags as flat objects.
        """
        needle = text.casefold()
        return [
            tag
            for tag in self.index().all(include_internal=include_internal)
            if (tag.name.casefold() == needle if exact else needle in tag.name.casefold())
        ]

    def assigned_tag_ids(self, item_id: int) -> set[int]:
        """Return the ids of tags directly assigned to an item."""
        table = self._db.tables.image_tags
        rows = self._db.connection.execute(select(table.c.tagid).where(table.c.imageid == item_id))
        return {int(row[0]) for row in rows}

    def assigned_tag_ids_bulk(
        self,
        item_ids: Iterable[int],
    ) -> dict[int, set[int]]:
        """Return directly assigned tag ids for each item id.

        Missing items map to empty sets. Duplicate ids are ignored.
        """
        ids = list(dict.fromkeys(item_ids))
        result: dict[int, set[int]] = {item_id: set() for item_id in ids}
        if not ids:
            return result

        table = self._db.tables.image_tags
        for chunk in chunked(ids, 900):
            rows = self._db.connection.execute(
                select(table.c.imageid, table.c.tagid).where(table.c.imageid.in_(chunk))
            )
            for image_id, tag_id in rows:
                result[int(image_id)].add(int(tag_id))
        return result

    def item_ids_for_tag(
        self,
        tag_id: int,
        *,
        include_descendants: bool = True,
        status: ImageStatus | None = ImageStatus.VISIBLE,
        include_internal: bool = False,
    ) -> list[int]:
        """Return ids of items carrying a tag.

        Args:
            tag_id: Requested tag id.
            include_descendants: Include items tagged with descendant tags.
            status: Restrict to one item status, or ``None`` for any.
            include_internal: Allow an internal tag to be queried.

        Returns:
            Sorted item ids. Returns an empty list for an unknown tag or for an
            internal tag when internal tags are excluded.
        """
        index = self.index()
        tag = index.get(tag_id)
        if tag is None:
            return []
        if tag.is_internal and not include_internal:
            return []

        tag_ids = {tag_id}
        if include_descendants:
            tag_ids.update(
                child.id
                for child in index.descendants(
                    tag_id,
                    include_internal=include_internal,
                )
            )

        image_tags = self._db.tables.image_tags
        images = self._db.tables.images
        found: set[int] = set()
        for chunk in chunked(sorted(tag_ids), 900):
            stmt = (
                select(image_tags.c.imageid)
                .select_from(image_tags.join(images, images.c.id == image_tags.c.imageid))
                .where(image_tags.c.tagid.in_(chunk))
                .distinct()
            )
            if status is not None:
                stmt = stmt.where(images.c.status == int(status))
            found.update(int(row[0]) for row in self._db.connection.execute(stmt))
        return sorted(found)
