from __future__ import annotations

import errno
import json
import os
from datetime import datetime
from pathlib import Path
from typing import cast

import pytest

from piclab.organize.discovery import discover
from piclab.organize.errors import (
    CrossDeviceMoveError,
    DestinationConflictError,
    ExecutionError,
    JournalError,
)
from piclab.organize.executor import (
    JOURNAL_SCHEMA_VERSION,
    execute_plan,
    journal_path,
    resume_execution,
)
from piclab.organize.models import UnitMetadata
from piclab.organize.planner import (
    ActionKind,
    OrganizePlan,
    PlanDecisions,
    build_plan,
)

TIMESTAMP = datetime(2026, 12, 10, 16, 30, 12)
STEM = "20261210_163012"


def metadata(
    *,
    timestamp: datetime = TIMESTAMP,
    collection: bool = False,
    album: tuple[str, ...] = (),
) -> UnitMetadata:
    return UnitMetadata(
        timestamp=timestamp,
        is_collection=collection,
        album_labels=album,
        event_labels=(),
        item_ids=(1,),
        missing_members=(),
    )


def write_file(root: Path, relative: str, data: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def make_plan(
    root: Path,
    files: dict[str, bytes],
    *,
    collection: bool = False,
    album: tuple[str, ...] = (),
    keep_orphans: bool = False,
) -> OrganizePlan:
    root.mkdir(parents=True, exist_ok=True)
    for relative, data in files.items():
        write_file(root, relative, data)
    discovery = discover(root)
    resolved = {
        unit: metadata(collection=collection, album=album) if not unit.is_orphan else None
        for unit in discovery.units
    }
    return build_plan(
        root,
        discovery.units,
        resolved,
        keep_orphans=keep_orphans,
        unknown_files=discovery.unknown_files,
    )


def read_journal(root: Path) -> dict[str, object]:
    text = journal_path(root).read_text(encoding="utf-8")
    return cast("dict[str, object]", json.loads(text))


def action_of(plan: OrganizePlan, kind: ActionKind) -> Path:
    return next(action.destination for action in plan.actions if action.kind is kind)


def test_execute_moves_a_single_file_and_cleans_up(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"payload"})

    result = execute_plan(plan)

    destination = plan.actions[0].destination
    assert destination.read_bytes() == b"payload"
    assert not (root / "incoming/capture.jpg").exists()
    assert not (root / "incoming").exists()
    assert result.moved == 1
    assert result.copied == 0
    assert result.deleted_orphans == 0
    assert (root / "library").is_dir()
    assert (root / "collection").is_dir()
    assert not journal_path(root).parent.exists()


def test_collection_copies_to_library_then_moves_to_exports(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(
        root,
        {"incoming/capture.greycard.jpg": b"export"},
        collection=True,
        album=("Trip",),
    )

    result = execute_plan(plan)

    library_copy = action_of(plan, ActionKind.COPY)
    exports_move = action_of(plan, ActionKind.MOVE)
    assert library_copy.read_bytes() == b"export"
    assert exports_move.read_bytes() == b"export"
    assert not (root / "incoming/capture.greycard.jpg").exists()
    assert result.copied == 1
    assert result.moved == 1
    assert not journal_path(root).parent.exists()


def test_collection_xmp_is_copied_to_both_destinations(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(
        root,
        {
            "incoming/capture.greycard.jpg": b"export",
            "incoming/capture.JPG.xmp": b"sidecar",
        },
        collection=True,
        album=("Trip",),
    )

    execute_plan(plan)

    library = plan.units[0].library_directory
    exports = plan.units[0].event_directory
    assert library is not None
    assert exports is not None
    assert (library / f"{STEM}.jpg").read_bytes() == b"export"
    assert (library / f"{STEM}.jpg.xmp").read_bytes() == b"sidecar"
    assert (exports / "exports" / f"{STEM}.jpg").read_bytes() == b"export"
    assert (exports / "exports" / f"{STEM}.jpg.xmp").read_bytes() == b"sidecar"


def test_existing_destination_is_not_overwritten(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"source"})
    destination = plan.actions[0].destination
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"occupied")

    with pytest.raises(DestinationConflictError):
        execute_plan(plan)

    assert destination.read_bytes() == b"occupied"
    assert (root / "incoming/capture.jpg").read_bytes() == b"source"
    journal = read_journal(root)
    assert journal["schema_version"] == JOURNAL_SCHEMA_VERSION
    assert journal["root"] == str(root.resolve())
    assert journal["plan_hash"]
    units = journal["units"]
    assert isinstance(units, list)
    assert units[0]["status"] == "pending"


def test_resume_continues_after_a_destination_conflict(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"source"})
    destination = plan.actions[0].destination
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"occupied")

    with pytest.raises(DestinationConflictError):
        execute_plan(plan)
    destination.unlink()

    result = execute_plan(plan, resume=True)

    assert result.moved == 1
    assert destination.read_bytes() == b"source"
    assert not journal_path(root).parent.exists()


def test_resume_requires_a_journal(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"source"})

    with pytest.raises(JournalError, match="No journal"):
        execute_plan(plan, resume=True)


def test_existing_journal_requires_resume(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"source"})
    path = journal_path(root)
    path.parent.mkdir(parents=True)
    path.write_text("{}", encoding="utf-8")

    with pytest.raises(JournalError, match="interrupted journal"):
        execute_plan(plan)


def test_invalid_journal_is_rejected_on_resume(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"source"})
    path = journal_path(root)
    path.parent.mkdir(parents=True)
    path.write_text("not json", encoding="utf-8")

    with pytest.raises(JournalError, match="not valid JSON"):
        execute_plan(plan, resume=True)


def test_incompatible_plan_hash_is_rejected_on_resume(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"source"})
    destination = plan.actions[0].destination
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"occupied")
    with pytest.raises(DestinationConflictError):
        execute_plan(plan)

    path = journal_path(root)
    journal = read_journal(root)
    journal["plan_hash"] = "0" * 64
    path.write_text(json.dumps(journal), encoding="utf-8")

    with pytest.raises(JournalError, match="does not match"):
        execute_plan(plan, resume=True)


def test_source_size_change_is_rejected_on_resume(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"source"})
    destination = plan.actions[0].destination
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"occupied")
    with pytest.raises(DestinationConflictError):
        execute_plan(plan)

    destination.unlink()
    (root / "incoming/capture.jpg").write_bytes(b"grown source")

    with pytest.raises(ExecutionError, match="changed size"):
        execute_plan(plan, resume=True)
    assert journal_path(root).exists()


def test_copied_hash_is_journaled_and_resume_skips_the_copy(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(
        root,
        {"incoming/capture.greycard.jpg": b"export"},
        collection=True,
        album=("Trip",),
    )
    copy_destination = action_of(plan, ActionKind.COPY)
    move_destination = action_of(plan, ActionKind.MOVE)
    real_replace = os.replace

    def fail_on_move(source: str | Path, destination: str | Path) -> None:
        if Path(destination) == move_destination:
            raise OSError("simulated move failure")
        real_replace(source, destination)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(os, "replace", fail_on_move)
    try:
        with pytest.raises(ExecutionError):
            execute_plan(plan)
    finally:
        monkeypatch.undo()

    assert copy_destination.exists()
    assert (root / "incoming/capture.greycard.jpg").exists()
    journal = read_journal(root)
    units = cast("list[dict[str, object]]", journal["units"])
    actions = cast("list[dict[str, object]]", units[0]["actions"])
    copies = [action for action in actions if action["kind"] == "copy"]
    assert copies[0]["status"] == "completed"
    assert copies[0]["sha256"]

    result = execute_plan(plan, resume=True)

    assert result.copied == 0
    assert result.moved == 1
    assert move_destination.exists()
    assert not journal_path(root).parent.exists()


def test_failed_copy_removes_its_temporary_file(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(
        root,
        {"incoming/capture.greycard.jpg": b"export"},
        collection=True,
        album=("Trip",),
    )
    copy_destination = action_of(plan, ActionKind.COPY)
    real_replace = os.replace

    def fail_on_copy(source: str | Path, destination: str | Path) -> None:
        if Path(destination) == copy_destination:
            raise OSError("simulated copy failure")
        real_replace(source, destination)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(os, "replace", fail_on_copy)
    try:
        with pytest.raises(ExecutionError):
            execute_plan(plan)
    finally:
        monkeypatch.undo()

    assert copy_destination.parent.exists()
    assert not list(copy_destination.parent.glob(".*.piclab-tmp"))
    assert (root / "incoming/capture.greycard.jpg").exists()
    assert journal_path(root).exists()


def test_cross_device_move_is_reported_and_source_is_kept(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/capture.jpg": b"source"})
    destination = plan.actions[0].destination
    real_replace = os.replace

    def fail_with_exdev(source: str | Path, target: str | Path) -> None:
        if Path(target) == destination:
            raise OSError(errno.EXDEV, "cross-device link")
        real_replace(source, target)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(os, "replace", fail_with_exdev)
    try:
        with pytest.raises(CrossDeviceMoveError):
            execute_plan(plan)
    finally:
        monkeypatch.undo()

    assert (root / "incoming/capture.jpg").read_bytes() == b"source"
    assert journal_path(root).exists()


def test_empty_directories_are_removed_but_unknown_files_remain(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(
        root,
        {
            "incoming/nested/capture.jpg": b"source",
            "incoming/keep/notes.txt": b"notes",
        },
    )

    result = execute_plan(plan)

    assert not (root / "incoming/nested").exists()
    assert (root / "incoming/keep/notes.txt").read_bytes() == b"notes"
    assert root / "incoming" in result.remaining_directories
    assert root / "incoming/keep" in result.remaining_directories


def test_orphan_deletion_requires_confirmation(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(
        root,
        {
            "incoming/capture.jpg": b"source",
            "incoming/capture.dng.gcd": b"greycard",
        },
    )
    orphan = next(source for planned in plan.units for source in planned.orphan_sidecars).path

    result = execute_plan(plan)

    assert orphan.exists()
    assert result.deleted_orphans == 0


def test_confirmed_orphans_are_deleted(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(
        root,
        {
            "incoming/capture.jpg": b"source",
            "incoming/capture.dng.gcd": b"greycard",
        },
    )
    orphan = next(source for planned in plan.units for source in planned.orphan_sidecars).path

    result = execute_plan(plan, delete_orphans=True)

    assert not orphan.exists()
    assert result.deleted_orphans == 1


def test_keep_orphans_overrides_deletion_confirmation(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(
        root,
        {
            "incoming/capture.jpg": b"source",
            "incoming/capture.dng.gcd": b"greycard",
        },
        keep_orphans=True,
    )
    orphan = next(source for planned in plan.units for source in planned.orphan_sidecars).path

    result = execute_plan(plan, delete_orphans=True)

    assert orphan.exists()
    assert result.deleted_orphans == 0


def test_orphan_only_unit_is_deleted_after_confirmation(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    plan = make_plan(root, {"incoming/lost.xmp": b"sidecar"})

    result = execute_plan(plan, delete_orphans=True)

    assert not (root / "incoming/lost.xmp").exists()
    assert result.deleted_orphans == 1
    assert not journal_path(root).parent.exists()


def test_directory_rename_is_applied_before_moves(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    old = root / "library" / "2026" / "12_December" / "10_Old"
    old.mkdir(parents=True)
    write_file(root, "capture.jpg", b"payload")
    discovery = discover(root)
    plan = build_plan(
        root,
        discovery.units,
        {unit: metadata(album=("Old",)) for unit in discovery.units},
        PlanDecisions(day_labels={TIMESTAMP.date(): "New"}),
        unknown_files=discovery.unknown_files,
    )
    assert len(plan.directory_renames) == 1

    execute_plan(plan)

    new = root / "library" / "2026" / "12_December" / "10_New"
    assert not old.exists()
    assert new.is_dir()
    assert len(list(new.glob("*.jpg"))) == 1
    assert not (root / "capture.jpg").exists()


def test_resume_execution_continues_after_partial_moves(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    write_file(root, "incoming/a.jpg", b"a")
    write_file(root, "incoming/b.jpg", b"b")
    discovery = discover(root)
    units = sorted(discovery.units, key=lambda unit: unit.sort_key)
    assert [unit.source_stem for unit in units] == ["a", "b"]
    plan = build_plan(
        root,
        discovery.units,
        {
            units[0]: metadata(timestamp=datetime(2026, 12, 10, 10, 0, 0)),
            units[1]: metadata(timestamp=datetime(2026, 12, 10, 11, 0, 0)),
        },
        unknown_files=discovery.unknown_files,
    )
    second_destination = plan.units[1].actions[0].destination
    real_replace = os.replace

    def fail_on_second(source: str | Path, destination: str | Path) -> None:
        if Path(destination) == second_destination:
            raise OSError("simulated move failure")
        real_replace(source, destination)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(os, "replace", fail_on_second)
    try:
        with pytest.raises(ExecutionError):
            execute_plan(plan)
    finally:
        monkeypatch.undo()

    assert not (root / "incoming/a.jpg").exists()
    assert (root / "incoming/b.jpg").exists()
    assert journal_path(root).exists()

    result = resume_execution(root)

    assert result.moved == 1
    assert second_destination.exists()
    assert not (root / "incoming").exists()
    assert not journal_path(root).exists()


def test_resume_execution_requires_a_journal(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()

    with pytest.raises(JournalError, match="No journal"):
        resume_execution(root)
