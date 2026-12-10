"""Read titles, descriptions, and headlines from digiKam comments."""

# pyright: reportAny=false, reportExplicitAny=false
# Reflected SQLite rows are dynamically typed.
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from ..models import TextMetadata
from ..repositories._chunks import chunked
from ..schema import DEFAULT_COMMENT_LANGUAGE, CommentType

if TYPE_CHECKING:
    from ..repositories._protocol import DatabaseLike

# Only these comment types are exposed as title, description, and headline.
_TEXT_TYPES = {
    int(CommentType.COMMENT),
    int(CommentType.HEADLINE),
    int(CommentType.TITLE),
}


class TextService:
    """Read and select text metadata for items."""

    _db: DatabaseLike

    def __init__(self, db: DatabaseLike) -> None:
        """Store the database handle.

        Args:
            db: Structural database interface.
        """
        self._db = db

    def get(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> TextMetadata:
        """Return text metadata for one item. Missing items yield empty text."""
        return self.get_bulk([item_id], language=language)[item_id]

    def get_bulk(
        self,
        item_ids: Iterable[int],
        *,
        language: str | None = None,
    ) -> dict[int, TextMetadata]:
        """Return text metadata for many items.

        digiKam can store multiple languages per comment type. This method
        selects one row per type: the requested language if present, otherwise
        the default language (``x-default``).

        Args:
            item_ids: Item ids to look up. Duplicates are ignored.
            language: Preferred language code, or ``None`` for the default.

        Returns:
            A mapping from each unique id to :class:`TextMetadata`. Missing
            items map to an empty value.
        """
        ids = list(dict.fromkeys(item_ids))
        result: dict[int, TextMetadata] = {item_id: TextMetadata() for item_id in ids}
        if not ids:
            return result

        table = self._db.tables.image_comments
        rows_by_item: dict[int, dict[int, Any]] = defaultdict(dict)
        for chunk in chunked(ids, 900):
            rows = self._db.connection.execute(
                select(
                    table.c.imageid,
                    table.c.id,
                    table.c.type,
                    table.c.language,
                    table.c.comment,
                )
                .where(table.c.imageid.in_(chunk))
                .order_by(table.c.imageid, table.c.id)
            )
            for row in rows.mappings():
                type_value = int(row["type"])
                if type_value not in _TEXT_TYPES:
                    continue
                current = rows_by_item[row["imageid"]].get(type_value)
                # Keep the best-ranked language for each comment type.
                if current is None or _language_rank(row["language"], language) < _language_rank(
                    current["language"], language
                ):
                    rows_by_item[row["imageid"]][type_value] = row

        for item_id in ids:
            chosen = rows_by_item.get(item_id, {})
            result[item_id] = TextMetadata(
                title=_text(chosen.get(CommentType.TITLE)),
                description=_text(chosen.get(CommentType.COMMENT)),
                headline=_text(chosen.get(CommentType.HEADLINE)),
            )
        return result

    def get_title(self, item_id: int, *, language: str | None = None) -> str | None:
        """Return the title, or ``None``."""
        return self.get(item_id, language=language).title

    def get_description(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        """Return the description, or ``None``."""
        return self.get(item_id, language=language).description

    def get_comment(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        """Return the description; digiKam's Comment type is the caption."""
        return self.get_description(item_id, language=language)

    def get_headline(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        """Return the headline, or ``None``."""
        return self.get(item_id, language=language).headline


def _language_rank(value: str | None, preferred: str | None) -> int:
    """Rank a language row; lower is better.

    The requested language wins, followed by digiKam's default language, then
    any other language. Without a request, the default language wins.
    """
    if preferred is not None:
        if value == preferred:
            return 0
        if value == DEFAULT_COMMENT_LANGUAGE:
            return 1
        return 2
    return 0 if value == DEFAULT_COMMENT_LANGUAGE else 1


def _text(row: Any) -> str | None:
    """Extract a comment value from a selected row, or ``None``."""
    if row is None:
        return None
    value = row["comment"]
    return str(value) if value is not None else None
