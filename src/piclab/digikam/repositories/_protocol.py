"""Structural database interface used by repositories.

Repositories need only reflected tables and a connection. Typing them against
this protocol avoids an import cycle with ``DigiKamDatabase`` and lets tests
use the fixture harness.
"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy.engine import Connection

from ..schema import Tables


class DatabaseLike(Protocol):
    """Minimal read-only database surface required by repositories."""

    @property
    def tables(self) -> Tables:
        """Return the reflected table handles."""
        ...

    @property
    def connection(self) -> Connection:
        """Return a connection suitable for read-only queries."""
        ...
