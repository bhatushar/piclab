# Database library

`piclab.digikam` provides read-only access to a digiKam SQLite database. It
exposes media items, albums, tags, capture dates, GPS coordinates, and text
metadata without writing to the database or requiring digiKam to be stopped.

The library is built on SQLAlchemy 2.x Core and reflected tables. It uses no
ORM sessions and no migrations; digiKam remains the owner of the schema.

## Scope

Supported:

- Read-only database access with a hard write barrier.
- Album roots, albums, media items, and resolved filesystem paths.
- Capture dates with original wall-time and UTC modes.
- Assigned tags, nested tag trees, and bare tag names.
- Internal digiKam tag filtering.
- GPS coordinates and text metadata.
- Bulk lookups for item-based metadata.

Not supported:

- Writing, tagging, rating, or modifying the database.
- Reading thumbnail, similarity, or recognition databases.
- Parsing media files or sidecars for missing metadata.
- Recovering capture timezones that digiKam did not store.

## Reading paths

| If you want to… | Start here |
| --- | --- |
| Understand the architecture and invariants | [Design](design.md) |
| Understand capture-time behaviour | [Date-time semantics](semantics/date-time.md) |
| Understand tags and internal filtering | [Tag semantics](semantics/tags.md) |
| Open the database and query metadata | [Usage guide](usage.md) |
| Configure the database path and overrides | [Configuration](configuration.md) |
| Run or extend the test suite | [Test plan](test-plan.md) |

## Design at a glance

```mermaid
flowchart TD
    Config[piclab.toml] --> Loader[config loader]
    Loader --> Facade[DigiKamDatabase]
    Path[Database path] --> Facade
    Facade --> Engine[read-only SQLite engine]
    Engine --> Schema[reflected schema]
    Schema --> Repos[repositories]
    Repos --> Models[frozen models]
    Repos --> Metadata[metadata services]
    Metadata --> Facade
    Facade --> Caller[application code]
```

The read-only engine, reflected schema, repositories, and metadata services are
described in [Design](design.md).

## Code map

This map is the quickest way to find the source behind a concept. It references
every Python module in the library, including small internal helpers that are
documented with docstrings rather than separate pages.

### Foundation

| Source file | Role |
| --- | --- |
| `src/piclab/__init__.py` | Package entry point and forwarding `piclab.main` wrapper. |
| `src/piclab/config.py` | `piclab.toml` discovery, parsing, and validation. |
| `src/piclab/errors.py` | Shared `PicLabError` base class. |
| `src/piclab/sqlite/__init__.py` | SQLite helper exports. |
| `src/piclab/sqlite/engine.py` | Read-only SQLAlchemy engine factory. |

### digiKam foundation

| Source file | Role |
| --- | --- |
| `src/piclab/digikam/__init__.py` | Public facade, error exports, and `TimeZoneMode`. |
| `src/piclab/digikam/database.py` | `DigiKamDatabase` lifecycle and repositories. |
| `src/piclab/digikam/errors.py` | digiKam-specific error hierarchy. |
| `src/piclab/digikam/mapping.py` | Row-to-model conversion and date parsing. |
| `src/piclab/digikam/models.py` | Frozen dataclasses returned by the API. |
| `src/piclab/digikam/paths.py` | Album-root and filesystem path resolution. |
| `src/piclab/digikam/schema.py` | Table reflection, enums, and version checks. |

### Repositories

| Source file | Role |
| --- | --- |
| `src/piclab/digikam/repositories/__init__.py` | Repository package marker. |
| `src/piclab/digikam/repositories/_chunks.py` | Id chunking for SQLite parameter limits. |
| `src/piclab/digikam/repositories/_protocol.py` | Structural database protocol. |
| `src/piclab/digikam/repositories/albums.py` | Album-root and album queries. |
| `src/piclab/digikam/repositories/items.py` | Media-item queries and path enrichment. |
| `src/piclab/digikam/repositories/tags.py` | Tag queries and assignments. |
| `src/piclab/digikam/repositories/tags_index.py` | In-memory tag forest and internal filtering. |

### Metadata services

| Source file | Role |
| --- | --- |
| `src/piclab/digikam/metadata/__init__.py` | Metadata service exports. |
| `src/piclab/digikam/metadata/dates.py` | Capture-date fallback and timezone modes. |
| `src/piclab/digikam/metadata/gps.py` | GPS coordinate lookup. |
| `src/piclab/digikam/metadata/service.py` | Aggregate metadata facade. |
| `src/piclab/digikam/metadata/tags.py` | Three tag output shapes. |
| `src/piclab/digikam/metadata/text.py` | Titles, descriptions, and headlines. |
