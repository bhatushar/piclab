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

    ``mode=ro`` is the primary write barrier. ``PRAGMA query_only`` is applied
    to every DB-API connection as defence in depth. ``immutable=True`` is only
    for verified offline copies; never use it while digiKam may be running.
    """
    db_path = Path(path).expanduser().resolve()
    if not db_path.is_file():
        raise FileNotFoundError(db_path)

    query = "mode=ro&uri=true"
    if immutable:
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
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA query_only = ON")
            cursor.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
        finally:
            cursor.close()

    return engine
