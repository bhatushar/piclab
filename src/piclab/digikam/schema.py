from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import Final

from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from .errors import InvalidDatabaseError, UnsupportedSchemaError

logger = logging.getLogger(__name__)

SUPPORTED_DB_VERSION: Final[int] = 17
INTERNAL_TAG_ROOT_NAME: Final[str] = "_Digikam_Internal_Tags_"
INTERNAL_TAG_PROPERTY: Final[str] = "internalTag"
DEFAULT_COMMENT_LANGUAGE: Final[str] = "x-default"

REQUIRED_TABLES: Final[tuple[str, ...]] = (
    "AlbumRoots",
    "Albums",
    "Images",
    "ImageInformation",
    "ImagePositions",
    "ImageComments",
    "Tags",
    "TagsTree",
    "ImageTags",
    "TagProperties",
    "Settings",
)


class ImageStatus(IntEnum):
    UNDEFINED = 0
    VISIBLE = 1
    HIDDEN = 2
    TRASHED = 3
    OBSOLETE = 4


class ItemCategory(IntEnum):
    UNDEFINED = 0
    IMAGE = 1
    VIDEO = 2
    AUDIO = 3
    OTHER = 4


class AlbumRootType(IntEnum):
    UNDEFINED = 0
    HARDWIRED = 1
    REMOVABLE = 2
    NETWORK = 3


class CommentType(IntEnum):
    UNDEFINED = 0
    COMMENT = 1
    HEADLINE = 2
    TITLE = 3


class DateSource(StrEnum):
    CREATION = "creation"
    DIGITIZATION = "digitization"
    MODIFICATION = "modification"


@dataclass(frozen=True, slots=True)
class Tables:
    metadata: MetaData
    album_roots: Table
    albums: Table
    images: Table
    image_information: Table
    image_positions: Table
    image_comments: Table
    tags: Table
    tags_tree: Table
    image_tags: Table
    tag_properties: Table
    settings: Table


def reflect_tables(engine: Engine) -> Tables:
    """Reflect the whole schema and return handles for the tables we use."""
    metadata = MetaData()
    try:
        metadata.reflect(bind=engine)
    except SQLAlchemyError as exc:
        raise InvalidDatabaseError("Could not reflect digiKam schema") from exc

    missing = sorted(set(REQUIRED_TABLES) - set(metadata.tables))
    if missing:
        raise InvalidDatabaseError("Missing required digiKam tables: " + ", ".join(missing))

    return Tables(
        metadata=metadata,
        album_roots=metadata.tables["AlbumRoots"],
        albums=metadata.tables["Albums"],
        images=metadata.tables["Images"],
        image_information=metadata.tables["ImageInformation"],
        image_positions=metadata.tables["ImagePositions"],
        image_comments=metadata.tables["ImageComments"],
        tags=metadata.tables["Tags"],
        tags_tree=metadata.tables["TagsTree"],
        image_tags=metadata.tables["ImageTags"],
        tag_properties=metadata.tables["TagProperties"],
        settings=metadata.tables["Settings"],
    )


def read_db_version(connection: Connection, tables: Tables) -> int:
    raw = connection.execute(
        select(tables.settings.c.value).where(tables.settings.c.keyword == "DBVersion")
    ).scalar_one_or_none()

    if raw is None:
        raise InvalidDatabaseError("Settings.DBVersion is missing")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise InvalidDatabaseError(f"Invalid Settings.DBVersion: {raw!r}") from exc


def validate_db_version(version: int, *, strict: bool = True) -> None:
    """Accept known versions; reject newer ones when strict.

    v17 only adds an unused ``ImageInformation.timeZone`` column, so older
    schema versions are usable. A newer version may have incompatible changes.
    """
    if version > SUPPORTED_DB_VERSION:
        message = f"digiKam schema {version} is newer than supported version {SUPPORTED_DB_VERSION}"
        if strict:
            raise UnsupportedSchemaError(message)
        logger.warning("%s; continuing because strict_version=False", message)
    elif version < SUPPORTED_DB_VERSION:
        logger.info(
            "digiKam schema %s is older than the tested version %s",
            version,
            SUPPORTED_DB_VERSION,
        )
