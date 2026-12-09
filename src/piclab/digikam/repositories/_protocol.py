from __future__ import annotations

from typing import Protocol

from sqlalchemy.engine import Connection

from ..schema import Tables


class DatabaseLike(Protocol):
    @property
    def tables(self) -> Tables: ...

    @property
    def connection(self) -> Connection: ...
