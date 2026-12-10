"""Aggregate item metadata behind a single service."""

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
    """Database surface required by :class:`MetadataService`."""

    @property
    def items(self) -> ItemsRepository:
        """Return the item repository."""
        ...

    @property
    def tags(self) -> TagsRepository:
        """Return the tag repository."""
        ...

    @property
    def tables(self) -> Tables:
        """Return reflected table handles."""
        ...

    @property
    def connection(self) -> Connection:
        """Return a read-only connection."""
        ...


class MetadataService:
    """Expose aggregate and per-field metadata access.

    The service wires the date, tag, GPS, and text services together and
    delegates item and path lookups to the repositories.
    """

    _db: MetadataDatabase
    dates: DateTimeService
    tags: TagService
    gps: GpsService
    text: TextService

    def __init__(self, db: MetadataDatabase) -> None:
        """Create the metadata services.

        Args:
            db: Object exposing items, tags, tables, and a connection.
        """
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

        The date is always the original wall time. Call :meth:`get_datetime`
        with ``timezone=TimeZoneMode.UTC`` when an instant is needed.

        Args:
            item_id: Item id.
            include_internal: Include internal digiKam tags.
            language: Preferred comment language.

        Returns:
            Aggregated metadata, or ``None`` if the item does not exist.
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
        """Aggregate metadata for an item found by filesystem path."""
        item = self._db.items.find_by_path(path)
        if item is None:
            return None
        return self.get_item(
            item.id,
            include_internal=include_internal,
            language=language,
        )

    def get_datetime_info(self, item_id: int) -> DateTimeInfo | None:
        """Return date metadata for one item, or ``None``."""
        return self.dates.get_datetime_info(item_id)

    def get_datetime_infos(
        self,
        item_ids: Iterable[int],
    ) -> dict[int, DateTimeInfo | None]:
        """Return date metadata for many items."""
        return self.dates.get_datetime_infos(item_ids)

    def get_datetime(
        self,
        item_id: int,
        *,
        timezone: TimeZoneMode | str = TimeZoneMode.ORIGINAL,
        assume_tz: str | tzinfo | None = None,
    ) -> datetime | None:
        """Return an item's capture time in the requested timezone mode."""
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
        """Return capture times for many items."""
        return self.dates.get_datetimes(
            item_ids,
            timezone=timezone,
            assume_tz=assume_tz,
            strict=strict,
        )

    def get_tags(self, item_id: int, *, include_internal: bool = False) -> list[Tag]:
        """Return flat tags for one item."""
        return self.tags.get(item_id, include_internal=include_internal)

    def get_tags_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[Tag]]:
        """Return flat tags for many items."""
        return self.tags.get_bulk(item_ids, include_internal=include_internal)

    def get_tags_nested(
        self,
        item_id: int,
        *,
        include_internal: bool = False,
    ) -> list[TagNode]:
        """Return the nested tag forest for one item."""
        return self.tags.get_nested(item_id, include_internal=include_internal)

    def get_tags_nested_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[TagNode]]:
        """Return nested tag forests for many items."""
        return self.tags.get_nested_bulk(item_ids, include_internal=include_internal)

    def get_tags_base(
        self,
        item_id: int,
        *,
        include_internal: bool = False,
    ) -> list[BaseTag]:
        """Return bare-name tags for one item."""
        return self.tags.get_base(item_id, include_internal=include_internal)

    def get_tags_base_bulk(
        self,
        item_ids: Iterable[int],
        *,
        include_internal: bool = False,
    ) -> dict[int, list[BaseTag]]:
        """Return bare-name tags for many items."""
        return self.tags.get_base_bulk(item_ids, include_internal=include_internal)

    def get_gps(self, item_id: int) -> GpsPoint | None:
        """Return an item's GPS point, or ``None``."""
        return self.gps.get(item_id)

    def get_gps_bulk(
        self,
        item_ids: Iterable[int],
    ) -> dict[int, GpsPoint | None]:
        """Return GPS points for many items."""
        return self.gps.get_bulk(item_ids)

    def get_text(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> TextMetadata:
        """Return text metadata for one item."""
        return self.text.get(item_id, language=language)

    def get_text_bulk(
        self,
        item_ids: Iterable[int],
        *,
        language: str | None = None,
    ) -> dict[int, TextMetadata]:
        """Return text metadata for many items."""
        return self.text.get_bulk(item_ids, language=language)

    def get_title(self, item_id: int, *, language: str | None = None) -> str | None:
        """Return an item's title, or ``None``."""
        return self.text.get_title(item_id, language=language)

    def get_description(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        """Return an item's description, or ``None``."""
        return self.text.get_description(item_id, language=language)

    def get_comment(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        """Return an item's description; digiKam's Comment is the caption."""
        return self.text.get_comment(item_id, language=language)

    def get_headline(
        self,
        item_id: int,
        *,
        language: str | None = None,
    ) -> str | None:
        """Return an item's headline, or ``None``."""
        return self.text.get_headline(item_id, language=language)

    def find_item_id(
        self,
        path: str | Path,
        *,
        case_sensitive: bool = True,
    ) -> int | None:
        """Return the item id for a path, or ``None``."""
        item = self._db.items.find_by_path(path, case_sensitive=case_sensitive)
        return item.id if item is not None else None

    def resolve_path(self, item_id: int) -> Path | None:
        """Return an item's resolved path, or ``None``."""
        item = self._db.items.get(item_id)
        return item.path if item is not None else None
