"""Expose item tags in three shapes: flat, nested, and bare names."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Protocol

from ..models import BaseTag, Tag, TagNode, tag_sort_key

if TYPE_CHECKING:
    from ..repositories.tags import TagsRepository


class TagDatabase(Protocol):
    """Database surface required by :class:`TagService`."""

    @property
    def tags(self) -> TagsRepository:
        """Return the tag repository."""
        ...


class TagService:
    """Return assigned tags with paths, ancestors, or bare names."""

    _db: TagDatabase

    def __init__(self, db: TagDatabase) -> None:
        """Store the database handle.

        Args:
            db: Object exposing a ``tags`` repository.
        """
        self._db = db

    def get(self, item_id: int, *, include_internal: bool = False) -> list[Tag]:
        """Return assigned tags with full ancestral paths.

        This is the default flat shape. Ancestors appear only if assigned.

        Args:
            item_id: Item id.
            include_internal: Include internal digiKam tags.

        Returns:
            Tags sorted by full path, then id.
        """
        return self.get_bulk([item_id], include_internal=include_internal)[item_id]

    def get_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[Tag]]:
        """Return flat tags for many items.

        Missing items map to empty lists. Duplicate ids are ignored.
        """
        ids = list(dict.fromkeys(item_ids))
        assigned = self._db.tags.assigned_tag_ids_bulk(ids)
        index = self._db.tags.index()
        result: dict[int, list[Tag]] = {}
        for item_id in ids:
            tags = (index.get(tag_id) for tag_id in assigned[item_id])
            result[item_id] = sorted(
                (
                    tag
                    for tag in tags
                    if tag is not None and (include_internal or not tag.is_internal)
                ),
                key=tag_sort_key,
            )
        return result

    def get_nested(
        self,
        item_id: int,
        *,
        include_internal: bool = False,
    ) -> list[TagNode]:
        """Return assigned tags plus shared ancestors as a forest."""
        return self.get_nested_bulk(
            [item_id],
            include_internal=include_internal,
        )[item_id]

    def get_nested_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[TagNode]]:
        """Return nested tag forests for many items."""
        ids = list(dict.fromkeys(item_ids))
        assigned = self._db.tags.assigned_tag_ids_bulk(ids)
        index = self._db.tags.index()
        return {
            item_id: list(
                index.subtree(
                    assigned[item_id],
                    include_internal=include_internal,
                )
            )
            for item_id in ids
        }

    def get_base(
        self,
        item_id: int,
        *,
        include_internal: bool = False,
    ) -> list[BaseTag]:
        """Return assigned tags with bare names only."""
        return self.get_base_bulk(
            [item_id],
            include_internal=include_internal,
        )[item_id]

    def get_base_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[BaseTag]]:
        """Return bare-name tags for many items."""
        tags = self.get_bulk(item_ids, include_internal=include_internal)
        return {
            item_id: [BaseTag(id=tag.id, name=tag.name) for tag in values]
            for item_id, values in tags.items()
        }
