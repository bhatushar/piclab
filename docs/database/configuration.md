# Configuration

The library reads `piclab.toml`. Relative paths in the file resolve against the
file’s directory, not the process working directory.

## Minimal configuration

```toml
[digikam]
database = "digiKam/digikam4.db"
```

## Full reference

```toml
[digikam]
database = "digiKam/digikam4.db"
timeout = 5.0
immutable = false
strict_version = true

[digikam.album_roots]
# Key by root id or root label.
# 1 = "/Volumes/Photos/workspace"
# workspace = "/Volumes/Photos/workspace"
```

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `database` | string | required | Path to `digikam4.db`. |
| `timeout` | number | `5.0` | SQLite busy timeout in seconds. |
| `immutable` | boolean | `false` | Treat the file as immutable. Only for offline copies. |
| `strict_version` | boolean | `true` | Reject schemas newer than the supported version. |
| `album_roots` | table | empty | Relocate album roots by id or label. |

Validation rules:

- `database` must be a non-empty string.
- `timeout` must be a non-negative number and not a boolean.
- `immutable` and `strict_version` must be booleans.
- Album-root keys may be numeric ids or labels.
- Album-root values must be non-empty paths.

## Discovery order

`load_config()` chooses the config file in this order:

1. An explicit path passed by the caller.
2. `PICLAB_CONFIG`.
3. The nearest `piclab.toml` found while walking up from the working
   directory.

The upward search checks each directory for `piclab.toml` and stops after
checking a directory that contains `pyproject.toml`, so a config in an
unrelated ancestor is never used.

## Environment variables

| Variable | Effect |
| --- | --- |
| `PICLAB_CONFIG` | Alternative config file path. |
| `PICLAB_DIGIKAM_DB` | Overrides `[digikam].database`. |

`PICLAB_DIGIKAM_DB` is resolved against the current working directory when it
is relative. This makes it convenient for tests and ad-hoc runs:

```sh
PICLAB_DIGIKAM_DB="$PWD/digiKam/digikam4.db" uv run pytest tests/digikam/test_integration.py
```

## Album-root overrides

Album roots describe where digiKam stores media. If the library was moved or
mounted at a different path, override the root without changing the database.

```toml
[digikam.album_roots]
workspace = "/Volumes/Photos/workspace"
```

```python
db = DigiKamDatabase.from_config()
root = db.albums.get_root(1)
print(db.paths.root_path(root))
```

Programmatic overrides take precedence over the config file:

```python
db = DigiKamDatabase(
    "digiKam/digikam4.db",
    root_overrides={1: "/mnt/photos"},
)
```

Root keys are matched by id first, then by label.

## Programmatic loading

```python
from piclab.config import load_config
from piclab.digikam import DigiKamDatabase

config = load_config()
db = DigiKamDatabase.from_config(config)

# Or pass a path directly.
db = DigiKamDatabase.from_config(config_path="configs/archive.toml")
```

`from_config()` accepts either `config` or `config_path`, not both.

## Related documents

- [Database library overview](index.md)
- [Design](design.md)
- [Usage guide](usage.md)
- [Test plan](test-plan.md)
