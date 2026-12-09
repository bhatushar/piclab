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

_TEXT_TYPES = {
    int(CommentType.COMMENT),
    int(CommentType.HEADLINE),
    int(CommentType.TITLE),
}


class TextService:
    def __init__(self, db: DatabaseLike) -> None:
        self._db = db

    def get(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> TextMetadata:
        return self.get_bulk([item_id], language=language)[item_id]

    def get_bulk(
        self,
        item_ids: Iterable[int],
        *,
        language: str | None = None,
    ) -> dict[int, TextMetadata]:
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
        return self.get(item_id, language=language).title

    def get_description(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        return self.get(item_id, language=language).description

    def get_comment(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        """Alias for get_description: digiKam's Comment type is the caption."""
        return self.get_description(item_id, language=language)

    def get_headline(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        return self.get(item_id, language=language).headline


def _language_rank(value: str | None, preferred: str | None) -> int:
    if preferred is not None:
        return 0 if value == preferred else 1
    return 0 if value == DEFAULT_COMMENT_LANGUAGE else 1


def _text(row: Any) -> str | None:
    if row is None:
        return None
    value = row["comment"]
    return str(value) if value is not None else None
