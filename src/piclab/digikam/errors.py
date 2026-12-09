"""Exceptions raised by the digiKam library.

All errors derive from :class:`piclab.errors.PicLabError` so callers can catch
piclab failures with one base type.
"""

from piclab.errors import PicLabError


class DigiKamError(PicLabError):
    """Base class for digiKam library errors."""


class DatabaseNotFoundError(DigiKamError, FileNotFoundError):
    """The digiKam database file does not exist."""


class InvalidDatabaseError(DigiKamError):
    """The file is not a valid/expected digiKam database."""


class UnsupportedSchemaError(DigiKamError):
    """The database schema is newer than this library supports."""


class AmbiguousPathError(DigiKamError):
    """A path matched more than one database item."""


class TagCycleError(DigiKamError):
    """The tag parent chain contains a cycle."""


class TimezoneUnavailableError(DigiKamError):
    """UTC was requested but the item has no known or assumed timezone."""
