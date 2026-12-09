from __future__ import annotations

from typing import Any

import pytest

from piclab.digikam.metadata.gps import GpsService


def make_service(database: Any) -> GpsService:
    return GpsService(database)


def test_get_gps_point(repository_db: Any) -> None:
    point = make_service(repository_db).get(1)

    assert point is not None
    assert point.latitude == pytest.approx(17.4480840004815)
    assert point.longitude == pytest.approx(78.3856162998411)
    assert point.altitude == 526.0


def test_get_gps_point_without_numeric_coordinates(repository_db: Any) -> None:
    assert make_service(repository_db).get(2) is None


def test_get_gps_point_for_item_without_position(repository_db: Any) -> None:
    assert make_service(repository_db).get(3) is None
    assert make_service(repository_db).get(999) is None


def test_get_gps_points_bulk(repository_db: Any) -> None:
    result = make_service(repository_db).get_bulk([1, 2, 999, 1])

    assert list(result) == [1, 2, 999]
    assert result[1] is not None
    assert result[2] is None
    assert result[999] is None


def test_get_gps_points_empty_input(repository_db: Any) -> None:
    assert make_service(repository_db).get_bulk([]) == {}
