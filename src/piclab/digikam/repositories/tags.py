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
    def __init__(self, db: DatabaseLike) -> None:
        self._db = db

    def index(self) -> TagIndex:
        """Build a fresh index. digiKam may write while we are reading."""
        tags_table = self._db.tables.tags
        properties = self._db.tables.tag_properties
        rows = (
            self._db.connection.execute(select(tags_table).order_by(tags_table.c.id))
            .mappings()
            .all()
        )
        internal_ids = {
            int(row[0])
            for row in self._db.connection.execute(
                select(properties.c.tagid).where(properties.c.property == INTERNAL_TAG_PROPERTY)
            )
            if row[0] is not None
        }
        return TagIndex((to_tag(row) for row in rows), internal_ids=internal_ids)

    def list_tags(self, *, include_internal: bool = False) -> list[Tag]:
        return self.index().all(include_internal=include_internal)

    def tree(self, *, include_internal: bool = False) -> tuple[TagNode, ...]:
        return self.index().tree(include_internal=include_internal)

    def get_tag(self, tag_id: int) -> Tag | None:
        return self.index().get(tag_id)

    def tag_path(self, tag_id: int) -> tuple[str, ...] | None:
        return self.index().path(tag_id)

    def find_tags(
        self,
        text: str,
        *,
        exact: bool = False,
        include_internal: bool = False,
    ) -> list[Tag]:
        needle = text.casefold()
        return [
            tag
            for tag in self.index().all(include_internal=include_internal)
            if (tag.name.casefold() == needle if exact else needle in tag.name.casefold())
        ]

    def assigned_tag_ids(self, item_id: int) -> set[int]:
        table = self._db.tables.image_tags
        rows = self._db.connection.execute(select(table.c.tagid).where(table.c.imageid == item_id))
        return {int(row[0]) for row in rows}

    def assigned_tag_ids_bulk(
        self,
        item_ids: Iterable[int],
    ) -> dict[int, set[int]]:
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
