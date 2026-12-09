"""Read-only access to digiKam's core database."""

from .database import DigiKamDatabase
from .errors import (
    AmbiguousPathError,
    DatabaseNotFoundError,
    DigiKamError,
    InvalidDatabaseError,
    TagCycleError,
    TimezoneUnavailableError,
    UnsupportedSchemaError,
)
from .metadata import TimeZoneMode

__all__ = [
    "AmbiguousPathError",
    "DatabaseNotFoundError",
    "DigiKamDatabase",
    "DigiKamError",
    "InvalidDatabaseError",
    "TagCycleError",
    "TimeZoneMode",
    "TimezoneUnavailableError",
    "UnsupportedSchemaError",
]
