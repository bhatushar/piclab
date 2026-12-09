from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, tzinfo
from typing import TYPE_CHECKING, Protocol

from ..models import (
    BaseTag,
    DateTimeInfo,
    GpsPoint,
    ItemMetadata,
    Tag,
    TagNode,
    TextMetadata,
)
from .dates import DateTimeService, TimeZoneMode
from .gps import GpsService
from .tags import TagService
from .text import TextService

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.engine import Connection

    from ..repositories.items import ItemsRepository
    from ..repositories.tags import TagsRepository
    from ..schema import Tables


class MetadataDatabase(Protocol):
    @property
    def items(self) -> ItemsRepository: ...

    @property
    def tags(self) -> TagsRepository: ...

    @property
    def tables(self) -> Tables: ...

    @property
    def connection(self) -> Connection: ...


class MetadataService:
    def __init__(self, db: MetadataDatabase) -> None:
        self._db = db
        self.dates = DateTimeService(db)
        self.tags = TagService(db)
        self.gps = GpsService(db)
        self.text = TextService(db)

    def get_item(
        self,
        item_id: int,
        *,
        include_internal: bool = False,
        language: str | None = None,
    ) -> ItemMetadata | None:
        """Aggregate the supported metadata for one item.

        The date is always the original wall time. Call ``get_datetime`` with
        ``timezone=TimeZoneMode.UTC`` when an instant is needed.
        """
        item = self._db.items.get(item_id)
        if item is None:
            return None
        return ItemMetadata(
            item=item,
            date=self.dates.get_datetime_info(item_id),
            tags=tuple(self.tags.get(item_id, include_internal=include_internal)),
            gps=self.gps.get(item_id),
            text=self.text.get(item_id, language=language),
        )

    def get_item_by_path(
        self,
        path: str | Path,
        *,
        include_internal: bool = False,
        language: str | None = None,
    ) -> ItemMetadata | None:
        item = self._db.items.find_by_path(path)
        if item is None:
            return None
        return self.get_item(
            item.id,
            include_internal=include_internal,
            language=language,
        )

    def get_datetime_info(self, item_id: int) -> DateTimeInfo | None:
        return self.dates.get_datetime_info(item_id)

    def get_datetime_infos(
        self,
        item_ids: Iterable[int],
    ) -> dict[int, DateTimeInfo | None]:
        return self.dates.get_datetime_infos(item_ids)

    def get_datetime(
        self,
        item_id: int,
        *,
        timezone: TimeZoneMode | str = TimeZoneMode.ORIGINAL,
        assume_tz: str | tzinfo | None = None,
    ) -> datetime | None:
        return self.dates.get_datetime(
            item_id,
            timezone=timezone,
            assume_tz=assume_tz,
        )

    def get_datetimes(
        self,
        item_ids: Iterable[int],
        *,
        timezone: TimeZoneMode | str = TimeZoneMode.ORIGINAL,
        assume_tz: str | tzinfo | None = None,
        strict: bool = True,
    ) -> dict[int, datetime | None]:
        return self.dates.get_datetimes(
            item_ids,
            timezone=timezone,
            assume_tz=assume_tz,
            strict=strict,
        )

    def get_tags(self, item_id: int, *, include_internal: bool = False) -> list[Tag]:
        return self.tags.get(item_id, include_internal=include_internal)

    def get_tags_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[Tag]]:
        return self.tags.get_bulk(item_ids, include_internal=include_internal)

    def get_tags_nested(
        self,
        item_id: int,
        *,
        include_internal: bool = False,
    ) -> list[TagNode]:
        return self.tags.get_nested(item_id, include_internal=include_internal)

    def get_tags_nested_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[TagNode]]:
        return self.tags.get_nested_bulk(item_ids, include_internal=include_internal)

    def get_tags_base(
        self,
        item_id: int,
        *,
        include_internal: bool = False,
    ) -> list[BaseTag]:
        return self.tags.get_base(item_id, include_internal=include_internal)

    def get_tags_base_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[BaseTag]]:
        return self.tags.get_base_bulk(item_ids, include_internal=include_internal)

    def get_gps(self, item_id: int) -> GpsPoint | None:
        return self.gps.get(item_id)

    def get_gps_bulk(
        self,
        item_ids: Iterable[int],
    ) -> dict[int, GpsPoint | None]:
        return self.gps.get_bulk(item_ids)

    def get_text(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> TextMetadata:
        return self.text.get(item_id, language=language)

    def get_text_bulk(
        self,
        item_ids: Iterable[int],
        *,
        language: str | None = None,
    ) -> dict[int, TextMetadata]:
        return self.text.get_bulk(item_ids, language=language)

    def get_title(self, item_id: int, *, language: str | None = None) -> str | None:
        return self.text.get_title(item_id, language=language)

    def get_description(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        return self.text.get_description(item_id, language=language)

    def get_comment(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        return self.text.get_comment(item_id, language=language)

    def get_headline(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        return self.text.get_headline(item_id, language=language)

    def find_item_id(
        self,
        path: str | Path,
        *,
        case_sensitive: bool = True,
    ) -> int | None:
        item = self._db.items.find_by_path(path, case_sensitive=case_sensitive)
        return item.id if item is not None else None

    def resolve_path(self, item_id: int) -> Path | None:
        item = self._db.items.get(item_id)
        return item.path if item is not None else None
