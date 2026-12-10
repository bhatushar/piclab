"""Public facade for read-only digiKam database access.

``DigiKamDatabase`` composes the read-only engine, reflected schema,
repositories, and metadata services. It is the only entry point callers need.
"""

# pyright: reportAny=false, reportExplicitAny=false
# The generic query helpers expose SQLAlchemy's dynamically typed row values.
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from sqlalchemy import Executable, Row, RowMapping
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.engine.cursor import CursorResult

from piclab.config import PicLabConfig, load_config
from piclab.sqlite import create_readonly_sqlite_engine

from .errors import DatabaseNotFoundError
from .metadata.service import MetadataService
from .paths import PathResolver
from .repositories.albums import AlbumsRepository
from .repositories.items import ItemsRepository
from .repositories.tags import TagsRepository
from .schema import (
    Tables,
    read_db_version,
    reflect_tables,
    validate_db_version,
)


class DigiKamDatabase:
    """Read-only facade over a digiKam database.

    The connection is opened lazily and reused for the lifetime of the
    instance. Use the object as a context manager to release it
    deterministically.

    Attributes:
        path: Resolved filesystem path to the database.
        tables: Reflected table handles.
        db_version: Schema version reported by the database.
    """

    path: Path
    tables: Tables
    db_version: int
    _connection: Connection | None
    _engine: Engine
    _albums: AlbumsRepository
    _paths: PathResolver
    _items: ItemsRepository
    _tags: TagsRepository
    _metadata: MetadataService

    def __init__(
        self,
        path: str | Path,
        *,
        timeout: float = 5.0,
        immutable: bool = False,
        strict_version: bool = True,
        root_overrides: Mapping[int | str, str | Path] | None = None,
    ) -> None:
        """Open and validate a digiKam database.

        Args:
            path: Path to ``digikam4.db``.
            timeout: SQLite busy timeout in seconds.
            immutable: Treat the file as immutable. Only for offline copies.
            strict_version: Reject schemas newer than supported.
            root_overrides: Replacement album-root paths keyed by id or label.

        Raises:
            DatabaseNotFoundError: If the database file does not exist.
            InvalidDatabaseError: If required tables are missing or the
                version is invalid.
            UnsupportedSchemaError: If the schema is newer and strict.
        """
        db_path = Path(path).expanduser().resolve()
        if not db_path.is_file():
            raise DatabaseNotFoundError(str(db_path))

        self.path = db_path
        self._connection = None
        self._engine = create_readonly_sqlite_engine(
            db_path,
            timeout=timeout,
            immutable=immutable,
        )

        try:
            self.tables = reflect_tables(self._engine)
            with self._engine.connect() as connection:
                self.db_version = read_db_version(connection, self.tables)
            validate_db_version(self.db_version, strict=strict_version)

            self._albums = AlbumsRepository(self)
            self._paths = PathResolver(
                self._albums.list_roots(),
                overrides=root_overrides,
            )
            self._items = ItemsRepository(self, self._albums, self._paths)
            self._tags = TagsRepository(self)
            self._metadata = MetadataService(self)
        except Exception:
            # Do not leak the engine if schema validation or wiring fails.
            self._engine.dispose()
            raise

    @classmethod
    def from_config(
        cls,
        config: PicLabConfig | None = None,
        *,
        config_path: str | Path | None = None,
        root_overrides: Mapping[int | str, str | Path] | None = None,
    ) -> DigiKamDatabase:
        """Open the database described by ``piclab.toml``.

        Args:
            config: Already-loaded configuration.
            config_path: Explicit config path. Mutually exclusive with
                ``config``.
            root_overrides: Optional programmatic root overrides. When omitted,
                overrides from the config file are used.

        Returns:
            An open database facade.

        Raises:
            ValueError: If both ``config`` and ``config_path`` are provided.
            ConfigError: If the config cannot be loaded.
        """
        if config is not None and config_path is not None:
            raise ValueError("Pass either config or config_path, not both")
        cfg = config or load_config(config_path)
        digikam = cfg.digikam
        overrides = digikam.album_root_overrides if root_overrides is None else root_overrides
        return cls(
            digikam.database,
            timeout=digikam.timeout,
            immutable=digikam.immutable,
            strict_version=digikam.strict_version,
            root_overrides=overrides,
        )

    @property
    def engine(self) -> Engine:
        """Return the underlying read-only engine."""
        return self._engine

    @property
    def connection(self) -> Connection:
        """Return a reusable connection, opening one if necessary."""
        if self._connection is None or self._connection.closed:
            self._connection = self._engine.connect()
        return self._connection

    @property
    def albums(self) -> AlbumsRepository:
        """Return the album repository."""
        return self._albums

    @property
    def items(self) -> ItemsRepository:
        """Return the media-item repository."""
        return self._items

    @property
    def tags(self) -> TagsRepository:
        """Return the tag repository."""
        return self._tags

    @property
    def metadata(self) -> MetadataService:
        """Return the aggregate metadata service."""
        return self._metadata

    @property
    def paths(self) -> PathResolver:
        """Return the path resolver."""
        return self._paths

    def execute(
        self,
        statement: Executable,
        params: Mapping[str, Any] | None = None,
    ) -> CursorResult[Any]:
        """Execute a read-only SQLAlchemy statement."""
        return self.connection.execute(statement, params or {})

    def fetch_all(
        self,
        statement: Executable,
        params: Mapping[str, Any] | None = None,
    ) -> list[Row[Any]]:
        """Execute a statement and return all rows."""
        return list(self.connection.execute(statement, params or {}))

    def fetch_one(
        self,
        statement: Executable,
        params: Mapping[str, Any] | None = None,
    ) -> Row[Any] | None:
        """Execute a statement and return the first row, if any."""
        return self.connection.execute(statement, params or {}).first()

    def fetch_scalar(
        self,
        statement: Executable,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        """Execute a statement and return its first scalar value."""
        return self.connection.execute(statement, params or {}).scalar()

    def fetch_mappings(
        self,
        statement: Executable,
        params: Mapping[str, Any] | None = None,
    ) -> list[RowMapping]:
        """Execute a statement and return mapping-style rows."""
        return list(self.connection.execute(statement, params or {}).mappings())

    def close(self) -> None:
        """Close the connection and dispose the engine. Safe to call twice."""
        if self._connection is not None:
            self._connection.close()
            self._connection = None
        self._engine.dispose()

    def __enter__(self) -> Self:
        """Return the facade for use as a context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the database without suppressing exceptions."""
        self.close()
