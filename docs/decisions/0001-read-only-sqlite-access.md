# ADR 0001: Read-only SQLite access through SQLAlchemy Core

- **Status:** accepted
- **Date:** 2026-12-10
- **Decision owners:** piclab maintainers

## Context

piclab reads a database that digiKam owns and may write to while piclab is
running. A write, a schema migration, or a lingering connection could corrupt
the user's library or interfere with digiKam. The library also needs typed
results without maintaining a duplicate schema or an ORM mapping.

## Decision

Open the digiKam database read-only and query it with SQLAlchemy Core over
tables reflected at runtime.

- `src/piclab/sqlite/engine.py` builds the engine with `mode=ro&uri=true`,
  `PRAGMA query_only = ON`, `NullPool`, and `AUTOCOMMIT`.
- `immutable=1` is available only for verified offline copies.
- `src/piclab/digikam/schema.py` reflects the schema and exposes `Table`
  handles; there are no migrations and no write path.
- Repositories build Core `select()` statements directly on reflected tables.
- Rows are converted to frozen dataclasses in `src/piclab/digikam/mapping.py`.

## Alternatives considered

- **SQLAlchemy ORM with a declared model:** Would duplicate a schema digiKam
  owns and add sessions, identity maps, and lazy loading that the read-only use
  case does not need.
- **Raw `sqlite3` queries:** Would remove the SQL expression layer and make
  filtering, joins, and reflected table access more error-prone.
- **Writable connection with discipline:** Relies on callers not to write and
  cannot provide a hard barrier.

## Consequences

### Positive

- Writes are rejected independently at the URI, connection, and engine levels.
- Reflected tables follow digiKam upgrades without a migration step.
- The query layer stays small and explicit.

### Negative / trade-offs

- Reflected tables are dynamically typed, so a few modules narrow `Any` with
  module-level pyright directives.
- There is no write API, even for legitimate maintenance tasks.
- `immutable=1` is unsafe while digiKam is running and must stay opt-in.

### Follow-up

- None.
