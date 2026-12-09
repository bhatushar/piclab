from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, tzinfo
from enum import StrEnum
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import String, cast, select

from ..errors import TimezoneUnavailableError
from ..mapping import as_datetime
from ..models import DateTimeInfo
from ..repositories._chunks import chunked
from ..schema import DateSource, ItemCategory

if TYPE_CHECKING:
    from ..repositories._protocol import DatabaseLike


class TimeZoneMode(StrEnum):
    ORIGINAL = "original"
    UTC = "utc"


class DateTimeService:
    def __init__(self, db: DatabaseLike) -> None:
        self._db = db

    def get_datetime_info(self, item_id: int) -> DateTimeInfo | None:
        return self.get_datetime_infos([item_id]).get(item_id)

    def get_datetime_infos(
        self,
        item_ids: Iterable[int],
    ) -> dict[int, DateTimeInfo | None]:
        ids = list(dict.fromkeys(item_ids))
        result: dict[int, DateTimeInfo | None] = {item_id: None for item_id in ids}
        if not ids:
            return result

        images = self._db.tables.images
        information = self._db.tables.image_information

        for chunk in chunked(ids, 900):
            stmt = (
                select(
                    images.c.id.label("item_id"),
                    images.c.category,
                    cast(information.c.creationDate, String).label("creation_date"),
                    cast(information.c.digitizationDate, String).label("digitization_date"),
                    cast(images.c.modificationDate, String).label("modification_date"),
                )
                .select_from(
                    images.outerjoin(
                        information,
                        information.c.imageid == images.c.id,
                    )
                )
                .where(images.c.id.in_(chunk))
            )
            for row in self._db.connection.execute(stmt).mappings():
                for column, source in (
                    ("creation_date", DateSource.CREATION),
                    ("digitization_date", DateSource.DIGITIZATION),
                    ("modification_date", DateSource.MODIFICATION),
                ):
                    value = as_datetime(row[column])
                    if value is not None:
                        result[row["item_id"]] = DateTimeInfo(
                            wall_time=value,
                            source=source,
                            category=ItemCategory(row["category"]),
                        )
                        break
        return result

    def get_datetime(
        self,
        item_id: int,
        *,
        timezone: TimeZoneMode | str = TimeZoneMode.ORIGINAL,
        assume_tz: str | tzinfo | None = None,
    ) -> datetime | None:
        return self.get_datetimes(
            [item_id],
            timezone=timezone,
            assume_tz=assume_tz,
            strict=True,
        )[item_id]

    def get_datetimes(
        self,
        item_ids: Iterable[int],
        *,
        timezone: TimeZoneMode | str = TimeZoneMode.ORIGINAL,
        assume_tz: str | tzinfo | None = None,
        strict: bool = True,
    ) -> dict[int, datetime | None]:
        mode = TimeZoneMode(timezone)
        if mode is TimeZoneMode.ORIGINAL:
            if assume_tz is not None:
                raise ValueError("assume_tz is only valid with TimeZoneMode.UTC")
            return {
                item_id: (info.wall_time if info is not None else None)
                for item_id, info in self.get_datetime_infos(item_ids).items()
            }

        infos = self.get_datetime_infos(item_ids)
        unresolved = [
            item_id
            for item_id, info in infos.items()
            if info is not None and not info.is_aware and assume_tz is None
        ]
        if unresolved and strict:
            ids = ", ".join(str(item_id) for item_id in sorted(unresolved))
            raise TimezoneUnavailableError(f"Timezone offset is unknown for item ids: {ids}")

        result: dict[int, datetime | None] = {}
        for item_id, info in infos.items():
            if info is None:
                result[item_id] = None
            elif info.is_aware or assume_tz is not None:
                result[item_id] = _to_utc(info, assume_tz)
            else:
                result[item_id] = None
        return result


def _to_utc(info: DateTimeInfo, assume_tz: str | tzinfo | None) -> datetime:
    value = info.wall_time
    if value.tzinfo is not None and value.utcoffset() is not None:
        return value.astimezone(UTC)
    if assume_tz is None:
        raise TimezoneUnavailableError("Timezone offset is unknown")
    return value.replace(tzinfo=_coerce_zone(assume_tz)).astimezone(UTC)


def _coerce_zone(value: str | tzinfo) -> tzinfo:
    if isinstance(value, str):
        try:
            return ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise TimezoneUnavailableError(f"Unknown timezone: {value!r}") from exc
    return value
