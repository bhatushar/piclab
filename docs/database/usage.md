# Usage guide

This guide shows the common read-only workflows. For configuration details see
[Configuration](configuration.md). For domain rules see
[Date-time semantics](semantics/date-time.md) and
[Tag semantics](semantics/tags.md).

## Open a database

```python
from piclab.digikam import DigiKamDatabase

# Explicit path
with DigiKamDatabase("digiKam/digikam4.db") as db:
    print(db.db_version)

# From piclab.toml
with DigiKamDatabase.from_config() as db:
    print(db.path)
```

`DigiKamDatabase` is a context manager. `close()` is idempotent, and the
connection is reopened lazily if the object is used after closing.

The remaining examples assume `db` is an open `DigiKamDatabase` instance.

## Query items and albums

```python
from piclab.digikam.schema import ItemCategory

item = db.items.get(42)
if item is not None:
    print(item.id, item.name, item.path, item.category)

# Default status filter is VISIBLE. Pass status=None to include every status.
items = db.items.find(status=None, limit=20, order_by=("name",))
videos = db.items.find(category=ItemCategory.VIDEO)

total = db.items.count(status=None)
```

`find()` accepts:

- `album_id`
- `name`
- `status` (`ImageStatus` or `None`)
- `category` (`ItemCategory` or `None`)
- `limit`, `offset`
- `order_by`, restricted to `id`, `name`, `modificationDate`, `fileSize`,
  and `manualOrder`

Other item helpers:

```python
db.items.get_many([1, 2, 3])
db.items.iter_all(status=None, batch_size=1000)
db.items.find_by_hash(unique_hash)
db.items.find_by_path("/photos/trip.jpg")
```

Albums and roots:

```python
db.albums.list_roots()
db.albums.get_root(1)
db.albums.list_albums(root_id=1)
db.albums.get_album(2)
db.albums.find_by_root_and_relative(1, "/trips/Goa")
```

Resolved paths are `pathlib.Path` values. Trashed items often have no album,
so their path is `None`. When album roots are nested, path matching uses the
longest matching root.

## Aggregate metadata

```python
metadata = db.metadata.get_item(42)
if metadata is not None:
    metadata.item  # MediaItem with resolved path
    metadata.date  # DateTimeInfo or None
    metadata.tags  # tuple[Tag, ...]
    metadata.gps  # GpsPoint or None
    metadata.text  # TextMetadata
```

`get_item()` always uses the original wall time for `metadata.date`. Request
UTC explicitly when an instant is needed.

```python
metadata = db.metadata.get_item_by_path("/photos/trip.jpg")
item_id = db.metadata.find_item_id("/photos/trip.jpg")
path = db.metadata.resolve_path(42)
```

## Bulk access

Bulk APIs de-duplicate ids and return a dict keyed by the unique ids.

```python
db.metadata.get_datetime_infos([1, 2, 3])
db.metadata.get_datetimes([1, 2, 3], timezone="utc", strict=False)
db.metadata.get_tags_bulk([1, 2, 3])
db.metadata.get_gps_bulk([1, 2, 3])
db.metadata.get_text_bulk([1, 2, 3])
```

Single-item metadata accessors return empty or `None` values for missing
items; `get_item()` returns `None`.

## Dates

```python
info = db.metadata.get_datetime_info(42)
if info is not None:
    print(info.wall_time, info.source, info.is_aware)

# Original wall time (default)
wall = db.metadata.get_datetime(42)

# UTC: requires a stored offset or an explicit assumption
utc = db.metadata.get_datetime(
    42,
    timezone="utc",
    assume_tz="Asia/Kolkata",
)
```

If UTC is requested for a naive value without `assume_tz`,
`TimezoneUnavailableError` is raised. Bulk calls can tolerate this with
`strict=False`, which maps unresolved items to `None`.

See [Date-time semantics](semantics/date-time.md) for the full decision flow.

## Tags

```python
# Flat: assigned tags only, with full ancestral paths
for tag in db.metadata.get_tags(42):
    print(tag.id, tag.display_path)

# Nested: assigned tags plus connecting ancestors
for node in db.metadata.get_tags_nested(42):
    print(node.tag.display_path)
    for child in node.children:
        print("  ", child.tag.name)

# Base: bare names only
for tag in db.metadata.get_tags_base(42):
    print(tag.id, tag.name)
```

Internal digiKam tags are hidden by default in listing, search, tag-shape, and
item-by-tag APIs. Pass `include_internal=True` to those APIs to include them.
Direct id lookups such as `get_tag()` and `tag_path()` return the requested tag
regardless.

Repository-level queries:

```python
db.tags.list_tags()
db.tags.tree()
db.tags.find_tags("trip")
db.tags.get_tag(5)
db.tags.tag_path(5)
db.tags.item_ids_for_tag(5, include_descendants=True)
```

See [Tag semantics](semantics/tags.md) for tree construction and filtering.

## GPS and text

```python
point = db.metadata.get_gps(42)
if point is not None:
    print(point.latitude, point.longitude, point.altitude)

text = db.metadata.get_text(42, language="en")
print(text.title, text.description, text.headline)

# Convenience accessors
db.metadata.get_title(42)
db.metadata.get_description(42)
db.metadata.get_comment(42)  # alias for description
db.metadata.get_headline(42)
```

If the requested language is unavailable, the library prefers digiKam’s
default language (`x-default`). Multi-language values are collapsed to one
value per comment type.

## Raw queries

Reflected tables remain available for custom read-only queries:

```python
from sqlalchemy import select

images = db.tables.images
rows = db.fetch_mappings(select(images.c.id, images.c.name).limit(10))
first = db.fetch_one(select(images).order_by(images.c.id))
name = db.fetch_scalar(select(images.c.name).where(images.c.id == 42))
result = db.execute(select(images.c.id))
```

Use `db.tables.metadata.tables` for any reflected table not exposed as a
named handle.

## Error handling

```python
from piclab.errors import ConfigError
from piclab.digikam import (
    AmbiguousPathError,
    DatabaseNotFoundError,
    InvalidDatabaseError,
    TagCycleError,
    TimezoneUnavailableError,
    UnsupportedSchemaError,
)
```

| Situation | Error |
| --- | --- |
| Config file is missing or invalid | `ConfigError` |
| Database path does not exist | `DatabaseNotFoundError` |
| Required digiKam tables are missing | `InvalidDatabaseError` |
| Schema is newer than supported | `UnsupportedSchemaError` |
| A path matches multiple items | `AmbiguousPathError` |
| The tag parent chain contains a cycle | `TagCycleError` |
| UTC requested without an offset or assumption | `TimezoneUnavailableError` |

The full taxonomy is in [Design](design.md#error-taxonomy).

For a newer schema, either upgrade the library or open with
`strict_version=False`, accepting that newer columns may be unhandled.

## Performance notes

- Prefer bulk methods when reading many items.
- `get_item()` performs several queries per item; use it for single-item
  display, not large exports.
- `iter_all()` streams items in batches.
- Call `close()` or use a context manager when done.

## Related documents

- [Database library overview](index.md)
- [Design](design.md)
- [Configuration](configuration.md)
- [Test plan](test-plan.md)
