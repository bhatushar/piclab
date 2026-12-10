"""Create SQLAlchemy engines that can only read SQLite databases."""

# pyright: reportAny=false, reportExplicitAny=false
# SQLAlchemy's connection-event API exposes untyped DB-API connections.
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool


def create_readonly_sqlite_engine(
    path: str | Path,
    *,
    timeout: float = 5.0,
    immutable: bool = False,
) -> Engine:
    """Open an existing SQLite database read-only.

    The engine combines several independent write barriers:

    - SQLite URI mode ``ro`` rejects writes at the connection level.
    - ``PRAGMA query_only`` is applied to every DB-API connection.
    - ``NullPool`` avoids retaining connections or file handles.
    - ``AUTOCOMMIT`` prevents implicit transactions.

    Args:
        path: Path to an existing SQLite database file.
        timeout: Busy timeout in seconds. SQLite waits this long for a lock
            instead of failing immediately.
        immutable: Treat the file as immutable. Only use this for verified
            offline copies; never while digiKam may be running.

    Returns:
        A SQLAlchemy engine configured for read-only access.

    Raises:
        FileNotFoundError: If ``path`` is not an existing file.
    """
    db_path = Path(path).expanduser().resolve()
    if not db_path.is_file():
        raise FileNotFoundError(db_path)

    # ``mode=ro`` is the primary barrier; ``uri=true`` enables the URI syntax.
    query = "mode=ro&uri=true"
    if immutable:
        # SQLite skips locking when immutable, so this is for static copies only.
        query += "&immutable=1"

    url = f"sqlite+pysqlite:///file:{quote(str(db_path), safe='/:')}?{query}"

    engine = create_engine(
        url,
        poolclass=NullPool,
        isolation_level="AUTOCOMMIT",
        connect_args={"timeout": timeout},
    )

    @event.listens_for(engine, "connect")
    def _configure(dbapi_connection: Any, _record: Any) -> None:
        """Apply the read-only pragmas whenever a connection is opened."""
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA query_only = ON")
            cursor.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
        finally:
            cursor.close()

    return engine
