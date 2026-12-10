"""In-memory tag tree with paths and internal-tag filtering."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace

from ..errors import TagCycleError
from ..models import Tag, TagNode, tag_sort_key
from ..schema import INTERNAL_TAG_ROOT_NAME

logger = logging.getLogger(__name__)


class TagIndex:
    """A computed view of digiKam tags.

    The index builds parent-child links, computes full paths, and marks
    internal tags and all of their descendants. It is immutable after
    construction.
    """

    _raw: dict[int, Tag]
    _children: dict[int, list[int]]
    _internal: set[int]
    _paths: dict[int, tuple[str, ...]]
    _tags: dict[int, Tag]

    def __init__(
        self,
        tags: Iterable[Tag],
        *,
        internal_ids: Iterable[int] = (),
    ) -> None:
        """Build the index from raw tags.

        Args:
            tags: Tags without computed paths or internal flags.
            internal_ids: Tag ids marked internal by ``TagProperties``.
        """
        self._raw = {tag.id: tag for tag in tags}
        self._children = defaultdict(list)
        for tag in self._raw.values():
            self._children[tag.parent_id].append(tag.id)
        for ids in self._children.values():
            ids.sort(key=lambda i: (self._raw[i].name.casefold(), i))

        seed = {tag_id for tag_id in internal_ids if tag_id in self._raw}
        root = next(
            (
                tag
                for tag in self._raw.values()
                if tag.parent_id == 0 and tag.name == INTERNAL_TAG_ROOT_NAME
            ),
            None,
        )
        if root is not None:
            seed.add(root.id)
        elif not seed:
            logger.warning(
                "No internal tag property and no %r root found",
                INTERNAL_TAG_ROOT_NAME,
            )

        # Internal subtrees may be nested arbitrarily deep, so propagate the
        # flag to every descendant, not just direct children.
        internal = set(seed)
        stack = list(seed)
        while stack:
            parent_id = stack.pop()
            for child_id in self._children.get(parent_id, ()):
                if child_id not in internal:
                    internal.add(child_id)
                    stack.append(child_id)

        self._internal = internal
        self._paths = {tag_id: self._compute_path(tag_id) for tag_id in self._raw}
        self._tags = {
            tag_id: replace(
                tag,
                path=self._paths[tag_id],
                is_internal=tag_id in internal,
            )
            for tag_id, tag in self._raw.items()
        }

    def get(self, tag_id: int) -> Tag | None:
        """Return a tag with its path and internal flag, or ``None``."""
        return self._tags.get(tag_id)

    def path(self, tag_id: int) -> tuple[str, ...] | None:
        """Return a tag's full path, or ``None`` if it does not exist."""
        tag = self._tags.get(tag_id)
        return tag.path if tag is not None else None

    def all(self, *, include_internal: bool = True) -> list[Tag]:
        """Return all tags sorted by path, optionally excluding internal tags."""
        return sorted(
            (tag for tag in self._tags.values() if include_internal or not tag.is_internal),
            key=tag_sort_key,
        )

    def ancestors(
        self,
        tag_id: int,
        *,
        include_internal: bool = True,
    ) -> list[Tag]:
        """Return ancestors from the root down to the tag's parent."""
        result: list[Tag] = []
        tag = self._tags.get(tag_id)
        while tag is not None and tag.parent_id != 0:
            tag = self._tags.get(tag.parent_id)
            if tag is None:
                break
            if include_internal or not tag.is_internal:
                result.append(tag)
        return list(reversed(result))

    def descendants(
        self,
        tag_id: int,
        *,
        include_internal: bool = True,
    ) -> list[Tag]:
        """Return all descendants sorted by path."""
        result: list[Tag] = []
        stack = list(self._children.get(tag_id, ()))
        while stack:
            child_id = stack.pop()
            tag = self._tags[child_id]
            if include_internal or not tag.is_internal:
                result.append(tag)
            stack.extend(self._children.get(child_id, ()))
        return sorted(result, key=tag_sort_key)

    def tree(self, *, include_internal: bool = False) -> tuple[TagNode, ...]:
        """Return the full tag forest, pruned to visible tags when requested."""
        keep = {tag.id for tag in self._tags.values() if include_internal or not tag.is_internal}
        return self._build_forest(keep)

    def subtree(
        self,
        tag_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> tuple[TagNode, ...]:
        """Return a forest containing the given tags and connecting ancestors.

        When internal tags are excluded, a visible tag below an internal
        ancestor is attached to its nearest visible ancestor (or the root).
        """
        keep = {tag_id for tag_id in tag_ids if tag_id in self._tags}
        if not include_internal:
            keep = {tag_id for tag_id in keep if not self._tags[tag_id].is_internal}

        for tag_id in list(keep):
            keep.update(
                tag.id
                for tag in self.ancestors(
                    tag_id,
                    include_internal=include_internal,
                )
            )
        return self._build_forest(keep)

    def _build_forest(self, keep: set[int]) -> tuple[TagNode, ...]:
        """Build a forest from ``keep``, reparenting around excluded tags."""
        parent_of_kept: dict[int, int] = {}
        for tag_id in keep:
            parent_id = self._tags[tag_id].parent_id
            # Walk past excluded ancestors so visible tags stay connected.
            while parent_id != 0 and parent_id not in keep:
                parent = self._raw.get(parent_id)
                if parent is None:
                    parent_id = 0
                    break
                parent_id = parent.parent_id
            parent_of_kept[tag_id] = parent_id if parent_id in keep else 0

        grouped: dict[int, list[int]] = defaultdict(list)
        for tag_id, parent_id in parent_of_kept.items():
            grouped[parent_id].append(tag_id)
        for ids in grouped.values():
            ids.sort(key=lambda i: (self._tags[i].name.casefold(), i))

        def build(parent_id: int) -> tuple[TagNode, ...]:
            """Recursively build nodes below ``parent_id``."""
            return tuple(
                TagNode(tag=self._tags[tag_id], children=build(tag_id))
                for tag_id in grouped.get(parent_id, ())
            )

        return build(0)

    def _compute_path(self, tag_id: int) -> tuple[str, ...]:
        """Walk parent links to build a path, raising on cycles."""
        parts: list[str] = []
        seen: set[int] = set()
        current = tag_id
        while current != 0:
            if current in seen:
                raise TagCycleError(f"Tag parent cycle at tag {current}")
            seen.add(current)
            tag = self._raw.get(current)
            if tag is None:
                break
            parts.append(tag.name)
            current = tag.parent_id
        return tuple(reversed(parts))
