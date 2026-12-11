# piclab

A collection of Python tools for managing a photo and video library. The
first component is `piclab.digikam`, a read-only library for querying a
digiKam SQLite database and retrieving media metadata.

## Features

- Read-only digiKam database access with an enforced write barrier.
- Media items, albums, and resolved filesystem paths.
- Capture dates with original wall-time and UTC modes.
- Tags in flat, nested, and bare-name shapes, with internal tags filtered.
- GPS coordinates, titles, descriptions, and headlines.
- Bulk lookups and raw SQL escape hatches via reflected tables.

## Requirements

- Python 3.15 or newer
- [uv](https://docs.astral.sh/uv/)
- A digiKam 4 database (`digikam4.db`)

## Install

```sh
uv sync
```

## Configure

Create `piclab.toml` at the project root:

```toml
[digikam]
database = "digiKam/digikam4.db"

# Optional: relocate album roots by id or label.
# [digikam.album_roots]
# workspace = "/Volumes/Photos/workspace"
```

Paths are relative to the config file. `PICLAB_DIGIKAM_DB` overrides the
database path, and `PICLAB_CONFIG` selects a different config file.

## Quick start

```python
from piclab.digikam import DigiKamDatabase

with DigiKamDatabase.from_config() as db:
    metadata = db.metadata.get_item(42)
    if metadata is not None:
        print(metadata.item.name, metadata.item.path)
        print(metadata.date.wall_time if metadata.date else None)
        print([tag.display_path for tag in metadata.tags])
```

Date handling is explicit: the default is the stored wall time. Ask for UTC
only when you can supply a stored offset or an assumption such as
`assume_tz="Asia/Kolkata"`.

## Documentation

| Document | Contents |
| --- | --- |
| [Database library overview](docs/database/index.md) | Scope, reading paths, code map. |
| [Design](docs/database/design.md) | Architecture, read-only access, lifecycle. |
| [Usage guide](docs/database/usage.md) | Task-oriented examples. |
| [Configuration](docs/database/configuration.md) | Config keys and env vars. |
| [Date-time semantics](docs/database/semantics/date-time.md) | Wall time, UTC, assumptions. |
| [Tag semantics](docs/database/semantics/tags.md) | Tag tree and output shapes. |
| [Test plan](docs/database/test-plan.md) | Test levels, fixtures, coverage. |

## Development

```sh
uv run pytest
uv run ruff check .
uv run basedpyright
```

Real-database tests are skipped unless a path is provided:

```sh
PICLAB_DIGIKAM_DB="$PWD/digiKam/digikam4.db" uv run pytest tests/digikam/test_integration.py
```

## Project layout

```text
src/piclab/          Library code
tests/               Test suite and fixture database
docs/                Subsystem documentation
piclab.toml          Local configuration
```
