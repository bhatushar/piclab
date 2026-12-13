from __future__ import annotations

import io
import json
from pathlib import Path
from typing import cast

import pytest

from piclab.cli import main
from piclab.move import executor
from piclab.move.errors import ExecutionError
from piclab.move.journal import JournalEntry, MoveJournal, journal_exists

from .helpers import snapshot, write_file


def load_payload(text: str) -> dict[str, object]:
    """Parse one JSON document from CLI output."""
    return cast("dict[str, object]", json.loads(text))


def prepare(tmp_path: Path) -> tuple[Path, Path]:
    """Create a small source and destination pair."""
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    write_file(source, "nested/b.txt", b"b")
    return source, destination


class TtyInput:
    """Minimal stdin stand-in that looks interactive to the CLI."""

    answer: str

    def __init__(self, answer: str) -> None:
        self.answer = answer

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        return self.answer


def test_move_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["move", "--help"])

    assert exit_info.value.code == 0
    assert "SRC DST" in capsys.readouterr().out


def test_json_plan_reports_entries_and_changes_nothing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, destination = prepare(tmp_path)
    monkeypatch.setattr("sys.stdin", TtyInput("y\n"))

    status = main(["move", str(source), str(destination), "--json"])

    payload = load_payload(capsys.readouterr().out)
    assert status == 0
    assert payload["status"] == "planned"
    assert payload["same_device"] is True
    assert payload["verify"] == "hash"
    assert [entry["relative"] for entry in cast("list[dict[str, object]]", payload["entries"])] == [
        "a.txt",
        "nested",
        "nested/b.txt",
    ]
    assert snapshot(source) == {
        "a.txt": b"a".hex(),
        "nested": "<dir>",
        "nested/b.txt": b"b".hex(),
    }
    assert snapshot(destination) == {}
    assert not journal_exists(destination)


def test_json_conflict_exits_two_and_changes_nothing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    write_file(source, "a.txt", b"new")
    write_file(destination, "a.txt", b"old")

    status = main(["move", str(source), str(destination), "--json"])

    payload = load_payload(capsys.readouterr().out)
    assert status == 2
    assert payload["status"] == "blocked"
    assert cast("dict[str, object]", payload["summary"])["issues"] == 1
    assert (source / "a.txt").read_bytes() == b"new"
    assert (destination / "a.txt").read_bytes() == b"old"


def test_dry_run_changes_nothing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, destination = prepare(tmp_path)

    status = main(["move", str(source), str(destination), "--dry-run"])

    out = capsys.readouterr().out
    assert status == 0
    assert "piclab move plan" in out
    assert (source / "a.txt").read_bytes() == b"a"
    assert snapshot(destination) == {}


def test_apply_with_yes_moves_everything(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, destination = prepare(tmp_path)

    status = main(["move", str(source), str(destination), "--yes"])

    out = capsys.readouterr().out
    assert status == 0
    assert "Applied: 2 entries moved" in out
    assert snapshot(source) == {}
    assert (destination / "a.txt").read_bytes() == b"a"
    assert (destination / "nested/b.txt").read_bytes() == b"b"
    assert not journal_exists(destination)


def test_interactive_confirmation_accepts_yes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, destination = prepare(tmp_path)
    monkeypatch.setattr("sys.stdin", TtyInput("yes\n"))

    status = main(["move", str(source), str(destination)])

    assert status == 0
    assert (destination / "a.txt").read_bytes() == b"a"
    assert snapshot(source) == {}


def test_non_interactive_run_requires_yes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, destination = prepare(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    status = main(["move", str(source), str(destination)])

    captured = capsys.readouterr()
    assert status == 2
    assert "Confirmation is required" in captured.err
    assert (source / "a.txt").read_bytes() == b"a"
    assert snapshot(destination) == {}


def test_json_execution_never_prompts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, destination = prepare(tmp_path)

    status = main(["move", str(source), str(destination), "--json"])

    assert status == 0
    assert load_payload(capsys.readouterr().out)["status"] == "planned"
    assert (source / "a.txt").read_bytes() == b"a"


def test_resume_without_journal_exits_one(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, destination = prepare(tmp_path)

    status = main(["move", str(source), str(destination), "--resume"])

    assert status == 1
    assert "No journal to resume" in capsys.readouterr().err


def test_json_resume_error_is_machine_readable(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, destination = prepare(tmp_path)

    status = main(["move", str(source), str(destination), "--resume", "--json"])

    payload = load_payload(capsys.readouterr().out)
    assert status == 1
    assert payload["status"] == "error"
    assert payload["exit_code"] == 1


def test_dry_run_cannot_be_combined_with_recovery(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, destination = prepare(tmp_path)

    status = main(["move", str(source), str(destination), "--resume", "--dry-run"])

    assert status == 2
    assert "--dry-run cannot be combined" in capsys.readouterr().err


def test_negative_reserve_bytes_exits_two(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, destination = prepare(tmp_path)

    status = main(["move", str(source), str(destination), "--reserve-bytes", "-1"])

    assert status == 2
    assert "--reserve-bytes" in capsys.readouterr().err


def test_revert_restores_an_interrupted_run(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, destination = prepare(tmp_path)
    source_before = snapshot(source)
    destination_before = snapshot(destination)
    calls = {"count": 0}
    real = executor._commit_entry  # pyright: ignore[reportPrivateUsage]

    def flaky(journal: MoveJournal, entry: JournalEntry) -> None:
        if calls["count"] >= 1:
            raise ExecutionError("injected failure")
        calls["count"] += 1
        real(journal, entry)

    monkeypatch.setattr(executor, "_commit_entry", flaky)
    interrupted = main(["move", str(source), str(destination), "--yes"])
    assert interrupted == 1
    assert journal_exists(destination)

    monkeypatch.setattr(executor, "_commit_entry", real)
    capsys.readouterr()
    status = main(["move", str(source), str(destination), "--revert"])

    out = capsys.readouterr().out
    assert status == 0
    assert "Reverted" in out
    assert snapshot(source) == source_before
    assert snapshot(destination) == destination_before
    assert not journal_exists(destination)


def test_verify_size_is_recorded_in_the_plan(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, destination = prepare(tmp_path)

    status = main(["move", str(source), str(destination), "--verify", "size", "--json"])

    assert status == 0
    assert load_payload(capsys.readouterr().out)["verify"] == "size"
