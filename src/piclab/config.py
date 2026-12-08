from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ConfigError

CONFIG_FILENAME = "piclab.toml"
CONFIG_ENV = "PICLAB_CONFIG"
DATABASE_ENV = "PICLAB_DIGIKAM_DB"
DEFAULT_TIMEOUT = 5.0


@dataclass(frozen=True, slots=True)
class DigiKamConfig:
    database: Path
    timeout: float = DEFAULT_TIMEOUT
    immutable: bool = False
    strict_version: bool = True
    album_root_overrides: dict[int | str, Path] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PicLabConfig:
    source: Path
    digikam: DigiKamConfig


def find_config_path(start: Path | None = None) -> Path | None:
    """Search upward from ``start`` (default: cwd) for piclab.toml.

    The search stops after inspecting the nearest directory containing a
    pyproject.toml, so a config in an unrelated ancestor is never used.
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
    """Load and validate piclab.toml.

    Precedence for the config file:
    1. explicit ``path``;
    2. ``PICLAB_CONFIG``;
    3. ``find_config_path()``.

    Relative paths inside the file are resolved against the config file's
    directory. ``PICLAB_DIGIKAM_DB``, when set, overrides the database path and
    is resolved against the current working directory if relative.
    """
    source = _config_source(path)
    try:
        raw = tomllib.loads(source.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Cannot read config file {source}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Invalid TOML in {source}: {exc}") from exc

    digikam_raw = raw.get("digikam")
    if not isinstance(digikam_raw, dict):
        raise ConfigError(f"{source} must contain a [digikam] table")

    database_raw = digikam_raw.get("database")
    if not isinstance(database_raw, str) or not database_raw.strip():
        raise ConfigError(f"{source} must set [digikam].database to a path")

    base = source.parent
    database = _resolve_path(base, database_raw)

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

    overrides_raw = digikam_raw.get("album_roots", {})
    if not isinstance(overrides_raw, dict):
        raise ConfigError("[digikam.album_roots] must be a table")
    overrides: dict[int | str, Path] = {}
    for key, value in overrides_raw.items():
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"[digikam.album_roots].{key} must be a path")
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


def _resolve_path(base: Path, value: str) -> Path:
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    return candidate.resolve()
