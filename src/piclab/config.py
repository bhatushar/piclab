"""Load and validate ``piclab.toml`` configuration.

The config file points at the digiKam database and may adjust connection
behaviour and album-root locations. Relative paths are resolved against the
directory containing the config file.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from .errors import ConfigError

CONFIG_FILENAME = "piclab.toml"
CONFIG_ENV = "PICLAB_CONFIG"
DATABASE_ENV = "PICLAB_DIGIKAM_DB"
DEFAULT_TIMEOUT = 5.0


@dataclass(frozen=True, slots=True)
class DigiKamConfig:
    """Validated digiKam settings.

    Attributes:
        database: Absolute path to ``digikam4.db``.
        timeout: SQLite busy timeout in seconds.
        immutable: Whether to treat the database as an immutable offline copy.
        strict_version: Whether to reject schemas newer than the supported
            version.
        album_root_overrides: Optional replacement paths keyed by root id or
            label.
    """

    database: Path
    timeout: float = DEFAULT_TIMEOUT
    immutable: bool = False
    strict_version: bool = True
    album_root_overrides: dict[int | str, Path] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PicLabConfig:
    """Top-level configuration plus the file it was loaded from."""

    source: Path
    digikam: DigiKamConfig


def find_config_path(start: Path | None = None) -> Path | None:
    """Search upward from ``start`` for ``piclab.toml``.

    The search stops after inspecting the nearest directory containing a
    ``pyproject.toml``, so a config in an unrelated ancestor is never used.

    Args:
        start: Directory to begin the search from. Defaults to the current
            working directory. A file path is converted to its parent.

    Returns:
        The discovered config path, or ``None`` if none was found.
    """
    current = (start or Path.cwd()).expanduser().resolve()
    if current.is_file():
        current = current.parent

    for directory in (current, *current.parents):
        candidate = directory / CONFIG_FILENAME
        if candidate.is_file():
            return candidate
        if (directory / "pyproject.toml").is_file():
            break
    return None


def load_config(path: str | os.PathLike[str] | None = None) -> PicLabConfig:
    """Load and validate ``piclab.toml``.

    Precedence for the config file:

    1. an explicit ``path``;
    2. ``PICLAB_CONFIG``;
    3. :func:`find_config_path`.

    Relative paths inside the file are resolved against the config file's
    directory. ``PICLAB_DIGIKAM_DB``, when set, overrides the database path and
    is resolved against the current working directory if relative.

    Args:
        path: Optional explicit config file path.

    Returns:
        The parsed configuration.

    Raises:
        ConfigError: If the file cannot be found, read, parsed, or validated.
    """
    source = _config_source(path)
    try:
        raw: dict[str, object] = tomllib.loads(source.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Cannot read config file {source}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Invalid TOML in {source}: {exc}") from exc

    digikam_raw = _table(raw.get("digikam"), f"{source} must contain a [digikam] table")

    database_raw = digikam_raw.get("database")
    if not isinstance(database_raw, str) or not database_raw.strip():
        raise ConfigError(f"{source} must set [digikam].database to a path")

    base = source.parent
    database = _resolve_path(base, database_raw)

    # Environment overrides are resolved against the process working directory
    # so they behave like command-line paths.
    override_raw = os.environ.get(DATABASE_ENV)
    if override_raw:
        database = _resolve_path(Path.cwd(), override_raw)

    timeout = digikam_raw.get("timeout", DEFAULT_TIMEOUT)
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout < 0:
        raise ConfigError("[digikam].timeout must be a non-negative number")

    immutable = digikam_raw.get("immutable", False)
    strict_version = digikam_raw.get("strict_version", True)
    if not isinstance(immutable, bool):
        raise ConfigError("[digikam].immutable must be a boolean")
    if not isinstance(strict_version, bool):
        raise ConfigError("[digikam].strict_version must be a boolean")

    overrides_raw = _table(
        digikam_raw.get("album_roots", {}),
        "[digikam.album_roots] must be a table",
    )
    overrides: dict[int | str, Path] = {}
    for key, value in overrides_raw.items():
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"[digikam.album_roots].{key} must be a path")
        # Numeric keys address roots by id; other keys address them by label.
        overrides[int(key) if key.isdigit() else key] = _resolve_path(base, value)

    return PicLabConfig(
        source=source,
        digikam=DigiKamConfig(
            database=database,
            timeout=float(timeout),
            immutable=immutable,
            strict_version=strict_version,
            album_root_overrides=overrides,
        ),
    )


def _config_source(path: str | os.PathLike[str] | None) -> Path:
    """Resolve the config file using explicit path, env var, then search."""
    if path is not None:
        source = Path(path).expanduser().resolve()
        if not source.is_file():
            raise ConfigError(f"Config file does not exist: {source}")
        return source

    env_path = os.environ.get(CONFIG_ENV)
    if env_path:
        source = Path(env_path).expanduser().resolve()
        if not source.is_file():
            raise ConfigError(f"{CONFIG_ENV} points to a missing file: {source}")
        return source

    found = find_config_path()
    if found is None:
        raise ConfigError(
            f"No {CONFIG_FILENAME} found. Create one with a [digikam] table or set {CONFIG_ENV}."
        )
    return found


def _table(value: object, message: str) -> dict[str, object]:
    """Return a TOML table, raising ``ConfigError`` for other value types."""
    if not isinstance(value, dict):
        raise ConfigError(message)
    return cast("dict[str, object]", value)


def _resolve_path(base: Path, value: str) -> Path:
    """Resolve a possibly relative config path against ``base``."""
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    return candidate.resolve()
