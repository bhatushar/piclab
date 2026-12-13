from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from piclab.move import executor
from piclab.move.discovery import plan_move
from piclab.move.errors import (
    ActiveJournalError,
    DestinationConflictError,
    ExecutionError,
    IntegrityError,
    JournalError,
    SourceChangedError,
    SourceUnavailableError,
)
from piclab.move.executor import execute_move, resume_move, revert_move
from piclab.move.journal import (
    JournalEntry,
    MoveJournal,
    build_journal,
    journal_exists,
    journal_path,
    read_journal,
    staging_directory,
    write_journal,
)
from piclab.move.models import MoveOptions, VerifyMode

from .helpers import force_cross_device, snapshot, write_file


def install_commit_failure(
    monkeypatch: pytest.MonkeyPatch,
    *,
    succeed: int,
) -> Callable[[MoveJournal, JournalEntry], None]:
    """Let ``succeed`` entries commit, then inject an execution failure."""
    real = executor._commit_entry  # pyright: ignore[reportPrivateUsage]
    calls = {"count": 0}

    def flaky(journal: MoveJournal, entry: JournalEntry) -> None:
        if calls["count"] >= succeed:
            raise ExecutionError("injected failure")
        calls["count"] += 1
        real(journal, entry)

    monkeypatch.setattr(executor, "_commit_entry", flaky)
    return real


def expected_destination(before: dict[str, str], source: dict[str, str]) -> dict[str, str]:
    """Return the destination snapshot expected after a complete move."""
    result = dict(before)
    result.update(source)
    return result


def test_same_device_move_merges_and_prunes_source(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    (destination / "shared").mkdir(parents=True)
    write_file(destination, "shared/keep.txt", b"keep")
    write_file(source, "a.txt", b"a")
    write_file(source, "shared/b.txt", b"b")
    write_file(source, "new/c.txt", b"c")
    (source / "empty").mkdir(parents=True)
    source_before = snapshot(source)
    destination_before = snapshot(destination)

    plan = plan_move(source, destination)
    result = execute_move(plan)

    assert result.entries_moved == 3
    assert result.entries_copied == 0
    assert result.directories_created == 2
    assert result.source_directories_removed == 3
    assert result.remaining_source_directories == ()
    assert snapshot(destination) == expected_destination(destination_before, source_before)
    assert snapshot(source) == {}
    assert not journal_exists(destination)


def test_cross_device_move_copies_then_removes_sources(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"alpha")
    write_file(source, "nested/b.txt", b"beta")
    force_cross_device(monkeypatch, destination)
    source_before = snapshot(source)
    destination_before = snapshot(destination)

    plan = plan_move(source, destination)
    assert not plan.same_device
    result = execute_move(plan)

    assert result.entries_moved == 2
    assert result.entries_copied == 2
    assert result.bytes_moved == 9
    assert snapshot(destination) == expected_destination(destination_before, source_before)
    assert snapshot(source) == {}
    assert not journal_exists(destination)


def test_size_verification_completes_a_cross_device_move(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"alpha")
    force_cross_device(monkeypatch, destination)

    plan = plan_move(source, destination, options=MoveOptions(verify=VerifyMode.SIZE))
    result = execute_move(plan)

    assert result.entries_copied == 1
    assert (destination / "a.txt").read_bytes() == b"alpha"
    assert snapshot(source) == {}


def test_symlinks_are_preserved_across_devices(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "target.txt", b"data")
    (source / "link.txt").symlink_to("target.txt")
    force_cross_device(monkeypatch, destination)

    plan = plan_move(source, destination)
    result = execute_move(plan)

    assert result.symlinks_moved == 1
    assert os.readlink(destination / "link.txt") == "target.txt"
    assert (destination / "target.txt").read_bytes() == b"data"


def test_metadata_is_preserved_across_devices(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    original = write_file(source, "photo.jpg", b"pixels")
    os.chmod(original, 0o640)
    mtime_ns = 1_600_000_000_123_456_789
    os.utime(original, ns=(mtime_ns, mtime_ns))
    force_cross_device(monkeypatch, destination)

    execute_move(plan_move(source, destination))

    moved = (destination / "photo.jpg").stat()
    assert moved.st_mode & 0o777 == 0o640
    assert moved.st_mtime_ns == mtime_ns


def test_blocked_plan_is_never_applied(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    write_file(source, "a.txt", b"new")
    write_file(destination, "a.txt", b"old")
    plan = plan_move(source, destination)

    with pytest.raises(ExecutionError, match="blocking issues"):
        execute_move(plan)

    assert (source / "a.txt").read_bytes() == b"new"
    assert (destination / "a.txt").read_bytes() == b"old"
    assert not journal_exists(destination)


def test_active_journal_blocks_a_fresh_run(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    plan = plan_move(source, destination)
    (destination / ".piclab-move").mkdir()

    with pytest.raises(ActiveJournalError):
        execute_move(plan)

    assert (source / "a.txt").read_bytes() == b"a"


def test_prepare_failure_keeps_source_and_journal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.bin", b"0123456789")
    force_cross_device(monkeypatch, destination)
    source_before = snapshot(source)
    destination_before = snapshot(destination)

    def disconnected(*args: object, **kwargs: object) -> tuple[Path, str]:
        raise SourceUnavailableError("simulated source disconnect")

    monkeypatch.setattr("piclab.move.fsops.copy_verified_to", disconnected)
    plan = plan_move(source, destination)

    with pytest.raises(SourceUnavailableError):
        execute_move(plan)

    assert snapshot(source) == source_before
    assert snapshot(destination) == destination_before
    assert journal_exists(destination)
    assert not (destination / "a.bin").exists()

    revert_move(source, destination)

    assert snapshot(source) == source_before
    assert snapshot(destination) == destination_before
    assert not journal_exists(destination)


def test_staged_run_resumes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    write_file(source, "nested/b.txt", b"b")
    force_cross_device(monkeypatch, destination)
    source_before = snapshot(source)
    destination_before = snapshot(destination)
    plan = plan_move(source, destination)
    real = install_commit_failure(monkeypatch, succeed=0)

    with pytest.raises(ExecutionError, match="injected failure"):
        execute_move(plan)

    assert journal_exists(destination)
    assert snapshot(source) == source_before
    assert any(staging_directory(destination).iterdir())

    monkeypatch.setattr(executor, "_commit_entry", real)
    result = resume_move(source, destination)

    assert result.entries_moved == 2
    assert snapshot(destination) == expected_destination(destination_before, source_before)
    assert snapshot(source) == {}
    assert not journal_exists(destination)


def test_staged_run_reverts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    write_file(source, "nested/b.txt", b"b")
    force_cross_device(monkeypatch, destination)
    source_before = snapshot(source)
    destination_before = snapshot(destination)
    plan = plan_move(source, destination)
    install_commit_failure(monkeypatch, succeed=0)

    with pytest.raises(ExecutionError):
        execute_move(plan)

    result = revert_move(source, destination)

    assert result.entries_reverted == 0
    assert snapshot(source) == source_before
    assert snapshot(destination) == destination_before
    assert not journal_exists(destination)


@pytest.mark.parametrize("cross_device", [False, True])
def test_partial_commit_resumes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    cross_device: bool,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    write_file(source, "b.txt", b"b")
    write_file(source, "c.txt", b"c")
    if cross_device:
        force_cross_device(monkeypatch, destination)
    source_before = snapshot(source)
    destination_before = snapshot(destination)
    plan = plan_move(source, destination)
    real = install_commit_failure(monkeypatch, succeed=1)

    with pytest.raises(ExecutionError, match="injected failure"):
        execute_move(plan)

    assert journal_exists(destination)
    monkeypatch.setattr(executor, "_commit_entry", real)
    resume_move(source, destination)

    assert snapshot(destination) == expected_destination(destination_before, source_before)
    assert snapshot(source) == {}
    assert not journal_exists(destination)


@pytest.mark.parametrize("cross_device", [False, True])
def test_partial_commit_reverts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    cross_device: bool,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    (destination / "shared").mkdir(parents=True)
    write_file(destination, "shared/keep.txt", b"keep")
    write_file(source, "a.txt", b"a")
    write_file(source, "shared/b.txt", b"b")
    (source / "empty").mkdir(parents=True)
    if cross_device:
        force_cross_device(monkeypatch, destination)
    source_before = snapshot(source)
    destination_before = snapshot(destination)
    plan = plan_move(source, destination)
    install_commit_failure(monkeypatch, succeed=1)

    with pytest.raises(ExecutionError):
        execute_move(plan)

    revert_move(source, destination)

    assert snapshot(source) == source_before
    assert snapshot(destination) == destination_before
    assert not journal_exists(destination)


def test_missing_staging_copy_is_an_integrity_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    force_cross_device(monkeypatch, destination)
    plan = plan_move(source, destination)
    install_commit_failure(monkeypatch, succeed=0)
    with pytest.raises(ExecutionError):
        execute_move(plan)
    for staged in staging_directory(destination).iterdir():
        staged.unlink()

    with pytest.raises(IntegrityError):
        resume_move(source, destination)


def test_source_change_blocks_execution(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    plan = plan_move(source, destination)
    (source / "a.txt").unlink()

    with pytest.raises(SourceChangedError):
        execute_move(plan)

    assert journal_exists(destination)


def test_destination_appearing_after_planning_is_not_overwritten(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"new")
    plan = plan_move(source, destination)
    write_file(destination, "a.txt", b"other")

    with pytest.raises(DestinationConflictError):
        execute_move(plan)

    assert (destination / "a.txt").read_bytes() == b"other"
    assert (source / "a.txt").read_bytes() == b"new"


def test_missing_journal_is_reported(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()

    with pytest.raises(JournalError):
        resume_move(source, destination)
    with pytest.raises(JournalError):
        revert_move(source, destination)


def test_resume_rejects_a_different_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    other = tmp_path / "other"
    destination = tmp_path / "destination"
    source.mkdir()
    other.mkdir()
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    force_cross_device(monkeypatch, destination)
    plan = plan_move(source, destination)
    install_commit_failure(monkeypatch, succeed=0)
    with pytest.raises(ExecutionError):
        execute_move(plan)

    with pytest.raises(JournalError, match="belongs to source"):
        resume_move(other, destination)


def test_empty_source_is_a_no_op(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()

    result = execute_move(plan_move(source, destination))

    assert result.entries_moved == 0
    assert result.directories_created == 0
    assert journal_exists(destination) is False
    assert source.is_dir()


def test_unplanned_source_directory_is_not_removed(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    plan = plan_move(source, destination)
    (source / "appeared-later").mkdir()

    execute_move(plan)

    assert snapshot(source) == {"appeared-later": "<dir>"}
    assert snapshot(destination) == {"a.txt": b"a".hex()}


def test_created_directory_keeps_source_permissions(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    private = source / "private"
    private.mkdir(parents=True)
    write_file(source, "private/a.txt", b"a")
    os.chmod(private, 0o700)

    execute_move(plan_move(source, destination))

    assert (destination / "private").stat().st_mode & 0o777 == 0o700


def test_source_content_change_with_same_size_blocks_execution(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    path = write_file(source, "a.txt", b"aaaa")
    plan = plan_move(source, destination)
    path.write_bytes(b"bbbb")
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1_000_000_000))

    with pytest.raises(SourceChangedError, match="modification time"):
        execute_move(plan)

    assert path.read_bytes() == b"bbbb"
    assert not (destination / "a.txt").exists()


@pytest.mark.parametrize("field", ["entries", "created_directories"])
def test_journal_rejects_paths_that_escape_the_root(
    tmp_path: Path,
    *,
    field: str,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    write_file(source, "a.txt", b"a")
    write_journal(destination, build_journal(plan_move(source, destination)))
    path = journal_path(destination)
    payload = cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8")))
    if field == "entries":
        entries = cast("list[dict[str, object]]", payload["entries"])
        entries[0]["relative"] = "../escape"
    else:
        payload["created_directories"] = ["../escape"]
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(JournalError, match="must stay below the root"):
        read_journal(destination)
