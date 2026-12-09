from __future__ import annotations

import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from piclab.digikam import DigiKamDatabase
from piclab.digikam.metadata import TimeZoneMode

pytestmark = pytest.mark.skipif(
    not os.environ.get("PICLAB_DIGIKAM_DB"),
    reason="PICLAB_DIGIKAM_DB not set",
)


def test_real_database() -> None:
    with DigiKamDatabase(os.environ["PICLAB_DIGIKAM_DB"]) as db:
        assert db.db_version == 17

        items = db.items.find(status=None, limit=1)
        assert items
        item = items[0]
        assert db.metadata.get_datetime_info(item.id) is not None
        assert isinstance(db.metadata.get_tags(item.id), list)


def test_real_database_is_read_only() -> None:
    with DigiKamDatabase(os.environ["PICLAB_DIGIKAM_DB"]) as db, pytest.raises(OperationalError):
        db.connection.execute(text("CREATE TABLE forbidden (id INTEGER)"))


def test_real_database_metadata_shapes() -> None:
    with DigiKamDatabase(os.environ["PICLAB_DIGIKAM_DB"]) as db:
        item = db.items.find(status=None, limit=1)[0]

        metadata = db.metadata.get_item(item.id)
        assert metadata is not None
        assert metadata.item.id == item.id

        base_tags = db.metadata.get_tags_base(item.id)
        assert all("/" not in tag.name for tag in base_tags)

        nested = db.metadata.get_tags_nested(item.id)
        assert isinstance(nested, list)

        original = db.metadata.get_datetime(item.id, timezone=TimeZoneMode.ORIGINAL)
        assert original is not None
