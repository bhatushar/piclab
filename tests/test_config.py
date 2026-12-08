from __future__ import annotations

from pathlib import Path

import pytest

from piclab.config import (
    CONFIG_ENV,
    CONFIG_FILENAME,
    DATABASE_ENV,
    find_config_path,
    load_config,
)
from piclab.errors import ConfigError


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CONFIG_ENV, raising=False)
    monkeypatch.delenv(DATABASE_ENV, raising=False)


def write_config(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


def test_load_config_resolves_relative_database(tmp_path: Path) -> None:
    config = write_config(
        tmp_path / CONFIG_FILENAME,
        '[digikam]\ndatabase = "digiKam/digikam4.db"\n',
    )

    loaded = load_config(config)

    assert loaded.source == config.resolve()
    assert loaded.digikam.database == (tmp_path / "digiKam" / "digikam4.db").resolve()
    assert loaded.digikam.timeout == 5.0
    assert loaded.digikam.immutable is False
    assert loaded.digikam.strict_version is True
    assert loaded.digikam.album_root_overrides == {}


def test_find_config_path_walks_up_to_project_root(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_config(project / "pyproject.toml", "")
    config = write_config(
        project / CONFIG_FILENAME,
        '[digikam]\ndatabase = "digikam4.db"\n',
    )
    nested = project / "src" / "package"
    nested.mkdir(parents=True)

    assert find_config_path(nested) == config.resolve()


def test_find_config_path_stops_at_project_boundary(tmp_path: Path) -> None:
    outer = write_config(
        tmp_path / CONFIG_FILENAME,
        '[digikam]\ndatabase = "digikam4.db"\n',
    )
    assert outer.is_file()

    project = tmp_path / "project"
    project.mkdir()
    write_config(project / "pyproject.toml", "")
    nested = project / "src"
    nested.mkdir()

    assert find_config_path(nested) is None


def test_load_config_uses_configured_config_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = write_config(
        tmp_path / "custom.toml",
        '[digikam]\ndatabase = "digikam4.db"\n',
    )
    monkeypatch.setenv(CONFIG_ENV, str(config))

    loaded = load_config()

    assert loaded.source == config.resolve()


def test_database_environment_overrides_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = write_config(
        tmp_path / CONFIG_FILENAME,
        '[digikam]\ndatabase = "db/digikam4.db"\n',
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(DATABASE_ENV, "override/digikam4.db")

    loaded = load_config(config)

    assert loaded.digikam.database == (tmp_path / "override" / "digikam4.db").resolve()


def test_album_root_overrides_accept_ids_and_labels(tmp_path: Path) -> None:
    external = tmp_path / "external"
    config = write_config(
        tmp_path / CONFIG_FILENAME,
        "\n".join(
            [
                "[digikam]",
                'database = "digikam4.db"',
                "",
                "[digikam.album_roots]",
                '1 = "library"',
                f'workspace = "{external}"',
                "",
            ]
        ),
    )

    loaded = load_config(config)

    assert loaded.digikam.album_root_overrides == {
        1: (tmp_path / "library").resolve(),
        "workspace": external.resolve(),
    }


def test_invalid_toml_raises_config_error(tmp_path: Path) -> None:
    config = write_config(
        tmp_path / CONFIG_FILENAME,
        '[digikam\ndatabase = "digikam4.db"\n',
    )

    with pytest.raises(ConfigError, match="Invalid TOML"):
        load_config(config)


def test_missing_digikam_table_raises_config_error(tmp_path: Path) -> None:
    config = write_config(tmp_path / CONFIG_FILENAME, "[other]\nkey = 1\n")

    with pytest.raises(ConfigError, match=r"\[digikam\]"):
        load_config(config)


def test_missing_database_raises_config_error(tmp_path: Path) -> None:
    config = write_config(tmp_path / CONFIG_FILENAME, "[digikam]\ntimeout = 1\n")

    with pytest.raises(ConfigError, match="database"):
        load_config(config)


def test_blank_database_raises_config_error(tmp_path: Path) -> None:
    config = write_config(
        tmp_path / CONFIG_FILENAME,
        '[digikam]\ndatabase = "   "\n',
    )

    with pytest.raises(ConfigError, match="database"):
        load_config(config)


@pytest.mark.parametrize("value", ["-1", "true", '"5"'])
def test_invalid_timeout_raises_config_error(tmp_path: Path, value: str) -> None:
    config = write_config(
        tmp_path / CONFIG_FILENAME,
        f'[digikam]\ndatabase = "digikam4.db"\ntimeout = {value}\n',
    )

    with pytest.raises(ConfigError, match="timeout"):
        load_config(config)


@pytest.mark.parametrize("key", ["immutable", "strict_version"])
def test_non_boolean_flags_raise_config_error(tmp_path: Path, key: str) -> None:
    config = write_config(
        tmp_path / CONFIG_FILENAME,
        f'[digikam]\ndatabase = "digikam4.db"\n{key} = "yes"\n',
    )

    with pytest.raises(ConfigError, match=key):
        load_config(config)


def test_invalid_album_root_value_raises_config_error(tmp_path: Path) -> None:
    config = write_config(
        tmp_path / CONFIG_FILENAME,
        '[digikam]\ndatabase = "digikam4.db"\n\n[digikam.album_roots]\n1 = 42\n',
    )

    with pytest.raises(ConfigError, match=r"album_roots"):
        load_config(config)


def test_missing_explicit_config_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="does not exist"):
        load_config(tmp_path / "absent.toml")


def test_missing_environment_config_raises_config_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CONFIG_ENV, str(tmp_path / "absent.toml"))

    with pytest.raises(ConfigError, match=CONFIG_ENV):
        load_config()


def test_no_config_found_raises_config_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_config(project / "pyproject.toml", "")
    monkeypatch.chdir(project)

    with pytest.raises(ConfigError, match="No piclab.toml"):
        load_config()
