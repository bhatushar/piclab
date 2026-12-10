from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

from piclab.digikam.errors import TimezoneUnavailableError
from piclab.digikam.metadata.dates import DateTimeService, TimeZoneMode
from piclab.digikam.schema import DateSource, ItemCategory

if TYPE_CHECKING:
    from .conftest import RepositoryDatabase


def make_service(database: RepositoryDatabase) -> DateTimeService:
    return DateTimeService(database)


def test_get_datetime_info_uses_creation_date(repository_db: RepositoryDatabase) -> None:
    info = make_service(repository_db).get_datetime_info(1)

    assert info is not None
    assert info.wall_time == datetime(2026, 1, 2, 3, 4, 5)
    assert info.source is DateSource.CREATION
    assert info.category is ItemCategory.IMAGE
    assert info.is_aware is False


def test_get_datetime_info_uses_digitization_when_needed(repository_db: RepositoryDatabase) -> None:
    info = make_service(repository_db).get_datetime_info(3)

    assert info is not None
    assert info.wall_time == datetime(2025, 1, 1, 0, 0, 0)
    assert info.source is DateSource.CREATION


def test_get_datetime_info_falls_back_to_modification_date(
    repository_db: RepositoryDatabase,
) -> None:
    info = make_service(repository_db).get_datetime_info(5)

    assert info is not None
    assert info.wall_time == datetime(2026, 1, 5, 6, 7, 8)
    assert info.source is DateSource.MODIFICATION


def test_get_datetime_info_reports_video_category(repository_db: RepositoryDatabase) -> None:
    info = make_service(repository_db).get_datetime_info(2)

    assert info is not None
    assert info.category is ItemCategory.VIDEO


def test_get_datetime_info_preserves_stored_offset(repository_db: RepositoryDatabase) -> None:
    info = make_service(repository_db).get_datetime_info(4)

    assert info is not None
    assert info.is_aware is True
    assert info.wall_time.utcoffset() == timedelta(hours=5, minutes=30)


def test_get_datetime_info_for_missing_item(repository_db: RepositoryDatabase) -> None:
    assert make_service(repository_db).get_datetime_info(999) is None


def test_get_datetime_infos_bulk(repository_db: RepositoryDatabase) -> None:
    infos = make_service(repository_db).get_datetime_infos([1, 5, 999, 1])

    assert list(infos) == [1, 5, 999]
    assert infos[1] is not None
    assert infos[5] is not None
    assert infos[5].source is DateSource.MODIFICATION
    assert infos[999] is None


def test_original_mode_returns_stored_wall_time(repository_db: RepositoryDatabase) -> None:
    value = make_service(repository_db).get_datetime(1)

    assert value == datetime(2026, 1, 2, 3, 4, 5)
    assert value is not None
    assert value.tzinfo is None


def test_original_mode_keeps_aware_stored_value(repository_db: RepositoryDatabase) -> None:
    value = make_service(repository_db).get_datetime(4)

    assert value is not None
    assert value.utcoffset() == timedelta(hours=5, minutes=30)


def test_original_mode_rejects_assume_tz(repository_db: RepositoryDatabase) -> None:
    with pytest.raises(ValueError, match="assume_tz"):
        make_service(repository_db).get_datetime(1, assume_tz="Asia/Kolkata")


def test_utc_mode_converts_aware_stored_value(repository_db: RepositoryDatabase) -> None:
    value = make_service(repository_db).get_datetime(4, timezone=TimeZoneMode.UTC)

    assert value == datetime(2026, 1, 3, 23, 36, 7, tzinfo=UTC)


def test_utc_mode_requires_zone_for_naive_value(repository_db: RepositoryDatabase) -> None:
    with pytest.raises(TimezoneUnavailableError, match="1"):
        make_service(repository_db).get_datetime(1, timezone="utc")


def test_utc_mode_accepts_assumed_zone_name(repository_db: RepositoryDatabase) -> None:
    value = make_service(repository_db).get_datetime(
        1,
        timezone="utc",
        assume_tz="Asia/Kolkata",
    )

    assert value == datetime(2026, 1, 1, 21, 34, 5, tzinfo=UTC)


def test_utc_mode_accepts_assumed_tzinfo(repository_db: RepositoryDatabase) -> None:
    value = make_service(repository_db).get_datetime(
        1,
        timezone="utc",
        assume_tz=timezone(timedelta(hours=5, minutes=30)),
    )

    assert value == datetime(2026, 1, 1, 21, 34, 5, tzinfo=UTC)


def test_utc_mode_rejects_unknown_zone(repository_db: RepositoryDatabase) -> None:
    with pytest.raises(TimezoneUnavailableError, match="Unknown"):
        make_service(repository_db).get_datetime(
            1,
            timezone="utc",
            assume_tz="Missing/Zone",
        )


def test_bulk_utc_strict_reports_unresolved_ids(repository_db: RepositoryDatabase) -> None:
    with pytest.raises(TimezoneUnavailableError, match="1"):
        make_service(repository_db).get_datetimes([1, 4], timezone="utc")


def test_bulk_utc_non_strict_leaves_unresolved_items_empty(
    repository_db: RepositoryDatabase,
) -> None:
    values = make_service(repository_db).get_datetimes(
        [1, 4],
        timezone="utc",
        strict=False,
    )

    assert values[1] is None
    assert values[4] == datetime(2026, 1, 3, 23, 36, 7, tzinfo=UTC)


def test_bulk_utc_with_assumed_zone(repository_db: RepositoryDatabase) -> None:
    values = make_service(repository_db).get_datetimes(
        [1, 4],
        timezone="utc",
        assume_tz="Asia/Kolkata",
    )

    assert values[1] == datetime(2026, 1, 1, 21, 34, 5, tzinfo=UTC)
    assert values[4] == datetime(2026, 1, 3, 23, 36, 7, tzinfo=UTC)


def test_bulk_original_mode(repository_db: RepositoryDatabase) -> None:
    values = make_service(repository_db).get_datetimes(
        [1, 4],
        timezone=TimeZoneMode.ORIGINAL,
    )

    assert values[1] == datetime(2026, 1, 2, 3, 4, 5)
    assert values[4] == datetime(
        2026,
        1,
        4,
        5,
        6,
        7,
        tzinfo=timezone(timedelta(hours=5, minutes=30)),
    )


def test_bulk_missing_items_return_none(repository_db: RepositoryDatabase) -> None:
    values = make_service(repository_db).get_datetimes([999], timezone="utc")

    assert values == {999: None}


def test_bulk_empty_input(repository_db: RepositoryDatabase) -> None:
    assert make_service(repository_db).get_datetimes([]) == {}
