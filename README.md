# piclab

A collection of Python tools for managing a photo and video library.

- `piclab.digikam` is a read-only library for querying a digiKam SQLite
  database and retrieving media metadata.
- `piclab organize` reorganizes an incoming media workspace into a dated
  `library/` and an event-based `collection/`.

## Features

Organizer:

- Filename-only discovery and asset-unit grouping.
- Metadata from the digiKam database only; no media or XMP parsing.
- Canonical `YYYYMMDD_HHMMSS[_xxx]` names.
- Dated library folders and collection event folders.
- Interactive conflict resolution plus a non-interactive failure mode.
- Dry-run plan, confirmation, atomic moves, journal, and resume.

Database library:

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

## Organize a workspace

Plan first, then apply:

```sh
uv run piclab organize /path/to/workspace --dry-run
uv run piclab organize /path/to/workspace
```

The workspace must be inside a configured digiKam album root. The organizer
discovers asset units, resolves capture time, Collection membership, and labels
from the database, asks for any ambiguous decisions, prints the plan, and only
then moves or copies files into `library/` and `collection/`.

Useful options:

- `--details` prints every planned file.
- `--json` writes a machine-readable plan and never prompts or mutates.
- `--non-interactive` fails instead of prompting.
- `--keep-orphans` keeps orphan sidecars.
- `--resume` continues an interrupted run from its journal.

See the [organizer overview](docs/organize/index.md) and
[specification](docs/organize/specification.md) for the full behaviour. After
applying a plan, rescan the workspace in digiKam because its stored paths are
stale.

## Quick start: database library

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
| [Documentation index](docs/README.md) | Reading paths for every subsystem. |
| [Media organizer overview](docs/organize/index.md) | Scope, CLI usage, workflow, and code map. |
| [Organizer specification](docs/organize/specification.md) | Roles, naming, routing, prompts, and execution rules. |
| [Organizer test plan](docs/organize/test-plan.md) | Test levels, fixtures, and coverage. |
| [Database library overview](docs/database/index.md) | Scope, reading paths, code map. |
| [Design](docs/database/design.md) | Architecture, read-only access, lifecycle. |
| [Usage guide](docs/database/usage.md) | Task-oriented examples. |
| [Configuration](docs/database/configuration.md) | Config keys and env vars. |
| [Date-time semantics](docs/database/semantics/date-time.md) | Wall time, UTC, assumptions. |
| [Tag semantics](docs/database/semantics/tags.md) | Tag tree and output shapes. |
| [Database test plan](docs/database/test-plan.md) | Test levels, fixtures, coverage. |
| [Architecture decisions](docs/decisions/index.md) | Accepted design decisions. |

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run basedpyright
```

Real-database tests are skipped unless a path is provided:

```sh
PICLAB_DIGIKAM_DB="$PWD/digiKam/digikam4.db" uv run pytest tests/digikam/test_integration.py
```

Organizer tests use temporary workspaces and a synthetic database; they never
touch real media or the configured database.

## Project layout

```text
src/piclab/          Library code and the piclab CLI
src/piclab/digikam/  Read-only digiKam database library
src/piclab/organize/ Media organizer
tests/digikam/       Database library tests and fixture database
tests/organize/      Organizer tests and synthetic workspace helpers
docs/                Subsystem documentation and architecture decisions
piclab.toml          Local configuration
```
