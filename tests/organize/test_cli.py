from __future__ import annotations

import pytest

from piclab import cli


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 0
    assert "organize" in capsys.readouterr().out


def test_top_level_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--help"])
    assert excinfo.value.code == 0


def test_organize_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["organize", "--help"])
    assert excinfo.value.code == 0


def test_unknown_subcommand_exits_two() -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["unknown"])
    assert excinfo.value.code == 2


def test_organize_requires_a_root() -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["organize"])
    assert excinfo.value.code == 2
