# Database library design

This document describes how the read-only digiKam library is structured, which
invariants it protects, and where each responsibility lives. For task-oriented
examples see the [usage guide](usage.md); for domain rules see
[date-time semantics](semantics/date-time.md) and
[tag semantics](semantics/tags.md).

## Goals

- Never modify the digiKam database.
- Minimise custom database code by using SQLAlchemy Core and reflected tables.
- Present stable, typed Python objects instead of raw rows.
- Make capture-time ambiguity explicit instead of guessing.
- Keep database access usable while digiKam is running.

## Architecture

```mermaid
flowchart TD
    subgraph Config
        TOML[piclab.toml or defaults] --> Loader[config.py]
    end

    subgraph Core
        Loader --> Facade[database.py<br/>DigiKamDatabase]
        Engine[sqlite/engine.py<br/>read-only engine] --> Facade
        Schema[schema.py<br/>reflection and versioning] --> Facade
    end

    subgraph Data
        Facade --> Albums[albums repository]
        Facade --> Items[items repository]
        Facade --> Tags[tags repository]
        Facade --> Paths[paths.py]
        Albums --> Mapping[mapping.py]
        Items --> Mapping
        Tags --> Mapping
        Mapping --> Models[models.py]
    end

    subgraph Metadata
        Facade --> Service[metadata/service.py]
        Service --> Dates[metadata/dates.py]
        Service --> TagService[metadata/tags.py]
        Service --> GPS[metadata/gps.py]
        Service --> Text[metadata/text.py]
        TagService --> Tags
    end
```

### Dependency direction

- `config.py` and `sqlite/` do not depend on digiKam code.
- `schema.py`, `models.py`, `mapping.py`, and `paths.py` are foundation modules.
- Repositories depend on the structural `DatabaseLike` protocol in
  `src/piclab/digikam/repositories/_protocol.py`, not on the concrete facade.
- Metadata services depend on repositories or narrow protocols.
- `DigiKamDatabase` is the composition root and the only public database entry
  point.

The narrow protocols keep repositories testable with the fixture harness and
avoid import cycles.

## Read-only access

`src/piclab/sqlite/engine.py` builds the engine with several independent
barriers:

| Mechanism | Purpose |
| --- | --- |
| `mode=ro&uri=true` | SQLite rejects writes at the file-connection level. |
| `PRAGMA query_only = ON` | Defence in depth on every DB-API connection. |
| `busy_timeout` | Waits briefly instead of failing during concurrent writes. |
| `NullPool` | No lingering pooled connections or open file handles. |
| `AUTOCOMMIT` | No implicit write transactions. |
| `immutable=1` | Optional; only for verified offline copies. |

Read-only mode is compatible with digiKam’s WAL mode. Do not use `immutable`
while digiKam is running, because SQLite will then assume the file cannot
change.

Any attempted write raises `sqlalchemy.exc.OperationalError`.

## Schema reflection and versioning

`src/piclab/digikam/schema.py` reflects the whole schema once per facade.

- `REQUIRED_TABLES` lists the core digiKam tables that must exist before the
  library opens a database. It is an integrity check rather than a list of
  every table that is queried: `TagsTree` is required, but the tag hierarchy is
  built from `Tags.pid`.
- Missing tables raise `InvalidDatabaseError`.
- `Settings.DBVersion` supplies the schema version.
- Version 17 is the tested schema.
- Older versions are accepted because the used columns are stable.
- Newer versions raise `UnsupportedSchemaError` when `strict_version=True`.
- `strict_version=False` logs a warning and continues.

`Tables` is a frozen handle bundle containing the `MetaData` and the specific
`Table` objects used by repositories. `Tables.metadata.tables` remains the
escape hatch for custom read-only queries.

## Data model

`src/piclab/digikam/models.py` defines frozen, slotted dataclasses:

| Model | Purpose |
| --- | --- |
| `AlbumRoot` | A digiKam album root and its configured location. |
| `Album` | A collection folder under a root. |
| `MediaItem` | A row from `Images`, optionally with a resolved path. |
| `Tag` | A tag with its parent, full path, and internal flag. |
| `TagNode` | One node in a tag forest. |
| `BaseTag` | A tag id and bare name. |
| `GpsPoint` | Decimal coordinates and optional orientation data. |
| `TextMetadata` | Title, description, and headline. |
| `DateTimeInfo` | Stored wall time, its source, and item category. |
| `ItemMetadata` | Aggregated metadata for one item. |

Enumerations in `schema.py` mirror digiKam integer columns:
`ImageStatus`, `ItemCategory`, `AlbumRootType`, and `CommentType`.
`DateSource` records which date column produced a value.

`src/piclab/digikam/mapping.py` converts SQLAlchemy rows to these models.
Dates are read as text and parsed without dropping a stored offset. See
[date-time semantics](semantics/date-time.md).

## Query strategy

Repositories use SQLAlchemy Core expressions directly on reflected tables.

- No ORM sessions, identity maps, or lazy loading.
- Id lists are de-duplicated and queried in chunks of 900 values, staying
  below SQLite parameter limits.
- Bulk results preserve the caller’s id order where the API promises it.
- `ItemsRepository.find()` validates the `order_by` allowlist before building
  SQL.
- Path enrichment loads album and root maps once per result batch.
- Tag data is loaded into an in-memory `TagIndex` per operation; there is no
  cross-call cache.

## Facade lifecycle

`src/piclab/digikam/database.py` composes the library:

1. Resolve and validate the database path.
2. Create the read-only engine.
3. Reflect tables and validate the schema version.
4. Build albums, paths, items, tags, and metadata services.
5. Dispose the engine if any initialization step fails.

The connection is created lazily and reused. If it is closed, the `connection`
property opens a new one. `close()` is idempotent and disposes the engine.
`DigiKamDatabase` is a context manager but does not swallow exceptions.

A single instance holds one connection and is not intended for concurrent use
from multiple threads. Create one instance per thread when parallel reads are
needed.

### Read path

```mermaid
sequenceDiagram
    participant Caller
    participant Facade as DigiKamDatabase
    participant Engine as read-only engine
    participant Repos as repositories
    participant Meta as MetadataService
    participant DB as digiKam SQLite

    Caller->>Facade: get_item(item_id)
    Facade->>Meta: get_item(item_id)
    Meta->>Repos: items.get(item_id)
    Repos->>Engine: execute SELECT
    Engine->>DB: read-only query
    DB-->>Engine: row
    Engine-->>Repos: row
    Repos-->>Meta: MediaItem with path
    Meta->>Repos: tags, dates, GPS, text
    Repos-->>Meta: metadata fragments
    Meta-->>Facade: ItemMetadata
    Facade-->>Caller: ItemMetadata
```

## Error taxonomy

| Error | Raised when |
| --- | --- |
| `ConfigError` | The config file is missing, unreadable, or invalid. |
| `DatabaseNotFoundError` | The database path is not a file. |
| `InvalidDatabaseError` | Tables are missing or `DBVersion` is invalid. |
| `UnsupportedSchemaError` | The schema is newer than the supported version. |
| `AmbiguousPathError` | A path or album matches multiple rows. |
| `TagCycleError` | The tag parent chain contains a cycle. |
| `TimezoneUnavailableError` | UTC is requested for a naive value without an assumption. |

All digiKam errors derive from `DigiKamError`, which derives from
`PicLabError`.

## Extension points

- Raw queries: `DigiKamDatabase.execute`, `fetch_all`, `fetch_one`,
  `fetch_scalar`, and `fetch_mappings`.
- Reflected tables: `db.tables.metadata.tables`.
- Root relocation: `root_overrides` or `[digikam.album_roots]`.
- Schema tolerance: `strict_version=False`.
- Offline copies: `immutable=True` only when digiKam is not running.

## Related documents

- [Database library overview](index.md)
- [Configuration](configuration.md)
- [Usage guide](usage.md)
- [Date-time semantics](semantics/date-time.md)
- [Tag semantics](semantics/tags.md)
- [Test plan](test-plan.md)
