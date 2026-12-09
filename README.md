# piclab

A collection of Python tools for managing a photo/video library. The
`piclab.digikam` package provides read-only access to a digiKam SQLite
database: items, albums, tags, dates, GPS coordinates, and captions.

Requires Python 3.15+ and [uv](https://docs.astral.sh/uv/).

## Configuration

`piclab.toml` lives at (or above) the working directory:

```toml
[digikam]
database = "digiKam/digikam4.db"
timeout = 5.0            # SQLite busy timeout in seconds
immutable = false        # only for verified offline copies
strict_version = true    # reject schemas newer than the supported version

[digikam.album_roots]    # optional: relocate album roots
# key may be a root id ("1") or a root label ("workspace")
# workspace = "/Volumes/Photos/workspace"
```

Relative paths are resolved against the directory containing `piclab.toml`.

Discovery order:

1. an explicit path passed to `load_config()`;
2. `PICLAB_CONFIG`;
3. the nearest `piclab.toml` found while walking up from the working directory
   (the search stops at the first directory containing `pyproject.toml`).

`PICLAB_DIGIKAM_DB` overrides the database path and is resolved against the
working directory when relative.

## Opening the database

```python
from piclab.digikam import DigiKamDatabase

# Explicit path
with DigiKamDatabase("digiKam/digikam4.db") as db:
    print(db.db_version)

# From piclab.toml
with DigiKamDatabase.from_config() as db:
    item = db.items.find(status=None, limit=1)[0]
    print(item.name, item.path)
```

The connection is opened lazily and reused. `close()` is idempotent; the
context manager does not swallow exceptions.

### Read-only guarantees

The engine opens SQLite with `mode=ro&uri=true`, disables the connection pool,
uses autocommit, and applies `PRAGMA query_only = ON` to every connection. Any
attempt to write raises `sqlalchemy.exc.OperationalError`.

### Raw queries

Reflected tables are available for custom read-only queries:

```python
from sqlalchemy import select

rows = db.fetch_mappings(select(db.tables.images.c.id).limit(10))
first = db.fetch_one(select(db.tables.images))
value = db.fetch_scalar(select(db.tables.images.c.name).where(db.tables.images.c.id == 1))
```

`db.execute()` returns the raw `CursorResult`; `db.tables.metadata.tables`
exposes every reflected table.

## Metadata

`db.metadata` aggregates the supported fields for an item:

```python
metadata = db.metadata.get_item(42)
if metadata is not None:
    metadata.item          # MediaItem, including resolved .path
    metadata.date          # DateTimeInfo | None
    metadata.tags          # tuple[Tag, ...]
    metadata.gps           # GpsPoint | None
    metadata.text          # TextMetadata (title/description/headline)
```

Individual fields are also available directly:

```python
db.metadata.get_gps(42)
db.metadata.get_text(42, language="en")
db.metadata.get_title(42)
db.metadata.get_description(42)
db.metadata.get_comment(42)    # alias for description
db.metadata.get_headline(42)
```

`get_*_bulk()` variants accept an iterable of item ids and return a dict keyed
by id. Missing items are omitted from metadata dicts or mapped to `None`.

Items can be located by path (case-sensitive by default):

```python
item_id = db.metadata.find_item_id("/photos/2026/trip.jpg")
metadata = db.metadata.get_item_by_path("/photos/2026/trip.jpg")
```

Albums and raw items are available from the repositories:

```python
from piclab.digikam.schema import ItemCategory

db.albums.list_roots()
db.albums.list_albums(root_id=1)
db.items.get(42)
db.items.find(category=ItemCategory.VIDEO)
db.items.count()
```

## Date-time semantics

digiKam stores naive local wall time in `ImageInformation` and falls back to
the item's modification date. `DateTimeInfo` reports both the value and where
it came from:

```python
info = db.metadata.get_datetime_info(42)
info.wall_time    # naive local wall time unless the DB stored an offset
info.source       # DateSource.CREATION / DIGITIZATION / MODIFICATION
info.is_aware     # True only when an offset was stored
```

`get_datetime()` returns the stored wall time by default. Requesting UTC
requires a stored offset or an explicit assumption:

```python
from piclab.digikam import TimeZoneMode
from piclab.digikam.errors import TimezoneUnavailableError

db.metadata.get_datetime(42)                                  # original wall time
db.metadata.get_datetime(42, timezone=TimeZoneMode.UTC)       # may raise TimezoneUnavailableError
db.metadata.get_datetime(42, timezone="utc", assume_tz="Asia/Kolkata")

# Bulk: strict raises on the first unresolved item, non-strict maps it to None
values = db.metadata.get_datetimes([1, 2, 3], timezone="utc", strict=False)
```

Passing `assume_tz` together with the original mode is a `ValueError`. The
library never guesses a timezone: if the value is naive and no assumption is
given, UTC conversion fails with `TimezoneUnavailableError`.

## Tag shapes

Tags are returned in three shapes. Internal digiKam tags are excluded by
default; pass `include_internal=True` to include them.

```python
# 1. Flat: assigned tags only, each with its full ancestral path.
for tag in db.metadata.get_tags(42):
    print(tag.id, tag.path, tag.display_path)   # ("People", "Tushar")

# 2. Nested: assigned tags plus the shared ancestor chain, as a forest.
for node in db.metadata.get_tags_nested(42):
    print(node.tag.display_path, [child.tag.name for child in node.children])

# 3. Base: bare names, no parents or paths.
for tag in db.metadata.get_tags_base(42):
    print(tag.id, tag.name)
```

Bulk variants: `get_tags_bulk`, `get_tags_nested_bulk`, `get_tags_base_bulk`.

Internal tags are detected from `TagProperties.internalTag` and the
`_Digikam_Internal_Tags_` subtree, then expanded to all descendants.

Repository-level access is also available:

```python
db.tags.list_tags()
db.tags.list_tags(include_internal=True)
db.tags.tree()
db.tags.find_tags("trip")
db.tags.item_ids_for_tag(tag_id)
```

## Schema support

The library targets digiKam database version 17. Older versions are readable
because the used columns are stable. A newer schema raises
`UnsupportedSchemaError` unless opened with `strict_version=False`. Unexpected
files raise `InvalidDatabaseError`; a missing file raises
`DatabaseNotFoundError`.

## Development

```sh
uv run pytest
uv run ruff check .
uv run mypy src
```

Real-database tests are skipped unless a database path is provided:

```sh
PICLAB_DIGIKAM_DB="$PWD/digiKam/digikam4.db" uv run pytest tests/test_integration.py
```

## Limitations

- Only `digikam4.db` is read; thumbnail and recognition databases are out of
  scope.
- Capture offsets are usually missing, so UTC cannot be derived for most items.
- Tags are loaded per operation (no cross-call cache).
- `get_item()` is not batched; use the bulk methods for many items.
- Multi-language comments are collapsed to one value per comment type.
- Ratings, colour labels, and EXIF camera details remain available through the
  reflected tables but are not modelled.
