from __future__ import annotations

import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from piclab.move import discovery, fsops
from piclab.move.discovery import plan_move
from piclab.move.models import Entry, EntryKind, Issue, IssueKind, MoveOptions, collision_key

from .helpers import force_cross_device, write_file


def test_ready_plan_merges_and_creates_directories(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    (destination / "shared").mkdir(parents=True)
    write_file(source, "a.txt", b"a")
    write_file(source, "shared/b.txt", b"b")
    write_file(source, "new/c.txt", b"c")
    (source / "empty").mkdir(parents=True)
    write_file(destination, "shared/keep.txt", b"k")

    plan = plan_move(source, destination)

    assert plan.ready
    assert plan.source == source.resolve()
    assert plan.destination == destination.resolve()
    relatives = [entry.relative.as_posix() for entry in plan.entries]
    assert relatives == sorted(relatives)
    assert [path.as_posix() for path in plan.merged_directories] == ["shared"]
    assert "new" in [path.as_posix() for path in plan.new_directories]
    assert "empty" in [path.as_posix() for path in plan.new_directories]
    assert plan.total_bytes == 3
    assert plan.same_device
    assert plan.free_bytes > 0


def test_file_conflict_blocks_the_plan(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    write_file(source, "photo.jpg", b"new")
    write_file(destination, "photo.jpg", b"old")

    plan = plan_move(source, destination)

    assert not plan.ready
    assert [issue.kind for issue in plan.issues] == [IssueKind.FILE_CONFLICT]
    assert plan.issues[0].destination == destination.resolve() / "photo.jpg"


@pytest.mark.parametrize("destination_is_directory", [True, False])
def test_directory_and_file_collisions_block_the_plan(
    tmp_path: Path,
    *,
    destination_is_directory: bool,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    if destination_is_directory:
        write_file(source, "trip", b"file")
        (destination / "trip").mkdir(parents=True)
        expected = IssueKind.DIRECTORY_CONFLICT
    else:
        (source / "trip").mkdir(parents=True)
        write_file(destination, "trip", b"file")
        expected = IssueKind.DIRECTORY_CONFLICT

    plan = plan_move(source, destination)

    assert not plan.ready
    assert expected in [issue.kind for issue in plan.issues]


def test_source_names_that_collide_after_normalization_are_rejected(tmp_path: Path) -> None:
    entries = [
        Entry(Path("caf\u00e9.jpg"), EntryKind.FILE),
        Entry(Path("cafe\u0301.jpg"), EntryKind.FILE),
    ]
    issues: list[Issue] = []

    discovery._check_name_collisions(  # pyright: ignore[reportPrivateUsage]
        entries,
        tmp_path,
        tmp_path,
        issues,
    )

    assert [issue.kind for issue in issues] == [IssueKind.NAME_COLLISION]
    assert "cafe" in issues[0].detail


def test_collision_key_folds_case_and_normalization() -> None:
    assert collision_key(Path("Trip/CAF\u00c9.JPG")) == collision_key(Path("trip/cafe\u0301.jpg"))


def test_hard_link_sets_are_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    first = write_file(source, "one.txt", b"shared")
    os.link(first, source / "two.txt")

    plan = plan_move(source, destination)

    assert [issue.kind for issue in plan.issues] == [IssueKind.HARDLINK_SET]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="requires FIFO support")
def test_special_files_are_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    os.mkfifo(source / "pipe")

    plan = plan_move(source, destination)

    assert [issue.kind for issue in plan.issues] == [IssueKind.UNSUPPORTED_ENTRY]


@pytest.mark.parametrize("shape", ["same", "destination-inside", "source-inside"])
def test_overlapping_roots_are_rejected(tmp_path: Path, *, shape: str) -> None:
    if shape == "same":
        source = tmp_path / "tree"
        destination = source
    elif shape == "destination-inside":
        source = tmp_path / "tree"
        destination = source / "inner"
    else:
        destination = tmp_path / "tree"
        source = destination / "inner"
    source.mkdir(parents=True, exist_ok=True)
    destination.mkdir(parents=True, exist_ok=True)

    plan = plan_move(source, destination)

    assert IssueKind.OVERLAP in [issue.kind for issue in plan.issues]


def test_missing_roots_are_reported(tmp_path: Path) -> None:
    missing_source = plan_move(tmp_path / "missing", tmp_path)
    missing_destination = plan_move(tmp_path, tmp_path / "missing")

    assert [issue.kind for issue in missing_source.issues] == [IssueKind.MISSING_PATH]
    assert [issue.kind for issue in missing_destination.issues] == [IssueKind.MISSING_PATH]


def test_existing_move_state_blocks_a_fresh_run(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    write_file(destination, ".piclab-move/journal.json", b"{}")

    plan = plan_move(source, destination)

    assert [issue.kind for issue in plan.issues] == [IssueKind.ACTIVE_JOURNAL]


def test_cross_device_plan_counts_bytes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.bin", b"1234")
    write_file(source, "nested/b.bin", b"56")
    force_cross_device(monkeypatch, destination)

    plan = plan_move(source, destination)

    assert plan.ready
    assert not plan.same_device
    assert plan.cross_device_bytes == plan.total_bytes == 6


def test_insufficient_space_blocks_the_plan(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    destination.mkdir()
    write_file(source, "a.bin", b"1234")
    force_cross_device(monkeypatch, destination)

    def fake_disk_usage(path: str | Path) -> SimpleNamespace:
        del path
        return SimpleNamespace(total=0, used=0, free=10)

    monkeypatch.setattr(shutil, "disk_usage", fake_disk_usage)
    plan = plan_move(source, destination, options=MoveOptions(reserve_bytes=100))

    assert IssueKind.INSUFFICIENT_SPACE in [issue.kind for issue in plan.issues]


def test_destination_subdirectory_on_another_filesystem_blocks_the_plan(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    write_file(source, "shared/a.txt", b"a")
    (destination / "shared").mkdir(parents=True)
    real = fsops.device_of
    shared = (destination / "shared").resolve()

    def fake(path: Path) -> int:
        candidate = Path(path).resolve()
        return -1 if candidate == shared else real(candidate)

    monkeypatch.setattr(fsops, "device_of", fake)

    plan = plan_move(source, destination)

    assert [issue.kind for issue in plan.issues] == [IssueKind.MULTIPLE_FILESYSTEMS]


def test_symlinks_are_entries_not_followed(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    write_file(source, "target.txt", b"data")
    (source / "link.txt").symlink_to("target.txt")

    plan = plan_move(source, destination)

    link = next(entry for entry in plan.entries if entry.relative.name == "link.txt")
    assert link.kind is EntryKind.SYMLINK
    assert link.link_target == "target.txt"
    assert plan.ready


def test_empty_source_is_ready(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()

    plan = plan_move(source, destination)

    assert plan.ready
    assert plan.entries == ()
