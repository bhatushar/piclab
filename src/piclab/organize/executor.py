"""Apply an organize plan with atomic moves and a resumable journal.

The executor owns every filesystem mutation. It moves files with ``os.replace``
on a single filesystem, copies once with size and SHA-256 verification when a
file must exist in both the library and a collection export, keeps a JSON
journal for recovery, and removes empty source directories after a successful
run.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import tempfile
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final, cast

from .errors import (
    CrossDeviceMoveError,
    DestinationConflictError,
    ExecutionError,
    IntegrityError,
    JournalError,
    OrganizeError,
)
from .models import SourceFile, source_member_key
from .planner import ActionKind, DirectoryRename, OrganizePlan, PlanAction, PlannedUnit

JOURNAL_DIRECTORY: Final[str] = ".piclab-organize"
"""Journal directory created directly below the workspace root."""

JOURNAL_FILENAME: Final[str] = "journal.json"
"""Journal filename inside the journal directory."""

JOURNAL_SCHEMA_VERSION: Final[int] = 1
"""Version of the serialized journal format."""

TEMP_SUFFIX: Final[str] = ".piclab-tmp"
"""Suffix used for temporary copies and journal writes."""

COPY_CHUNK_SIZE: Final[int] = 1024 * 1024
"""Read size used when hashing and copying files."""


class JournalStatus(StrEnum):
    """Lifecycle state of a journal unit or action."""

    PENDING = "pending"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """Counts and directories reported after applying a plan.

    Attributes:
        copied: Copy actions performed in this run.
        moved: Move actions performed in this run.
        deleted_orphans: Orphan sidecars deleted in this run.
        removed_directories: Empty source directories removed after the run.
        remaining_directories: Source directories still containing files.
    """

    copied: int
    moved: int
    deleted_orphans: int
    removed_directories: tuple[Path, ...]
    remaining_directories: tuple[Path, ...]


@dataclass(slots=True)
class _JournalAction:
    """One serialized action and its completion state."""

    source: Path
    destination: Path
    kind: ActionKind
    size: int
    status: JournalStatus = JournalStatus.PENDING
    sha256: str | None = None


@dataclass(slots=True)
class _JournalUnit:
    """One serialized unit and its completion state."""

    key: str
    sources: tuple[tuple[Path, int], ...]
    actions: list[_JournalAction]
    orphans: tuple[Path, ...]
    status: JournalStatus = JournalStatus.PENDING


@dataclass(slots=True)
class _Journal:
    """In-memory journal that serializes to ``journal.json``."""

    schema_version: int
    root: Path
    config_source: str | None
    db_path: str | None
    plan_hash: str
    keep_orphans: bool
    delete_orphans: bool
    created_at: str
    updated_at: str
    units: list[_JournalUnit] = field(default_factory=list[_JournalUnit])

    def unit(self, key: str) -> _JournalUnit | None:
        """Return the unit with ``key``, if it is present."""
        for unit in self.units:
            if unit.key == key:
                return unit
        return None


def journal_path(root: str | Path) -> Path:
    """Return the journal file path below a workspace root.

    Args:
        root: Workspace root.

    Returns:
        ``<root>/.piclab-organize/journal.json``.
    """
    return Path(root) / JOURNAL_DIRECTORY / JOURNAL_FILENAME


def execute_plan(
    plan: OrganizePlan,
    *,
    config_source: str | None = None,
    db_path: str | Path | None = None,
    delete_orphans: bool = False,
    resume: bool = False,
) -> ExecutionResult:
    """Apply a plan, journaling progress and supporting resume.

    Args:
        plan: Verified, read-only organize plan.
        config_source: Configuration file used for diagnostics.
        db_path: digiKam database used for diagnostics.
        delete_orphans: Delete confirmed orphan sidecars after their units.
        resume: Continue a compatible journal instead of starting fresh.

    Returns:
        Counts of completed work and the source-directory cleanup result.

    Raises:
        CrossDeviceMoveError: If a move crosses filesystem boundaries.
        DestinationConflictError: If a destination unexpectedly exists.
        ExecutionError: If a source is missing or a filesystem operation fails.
        IntegrityError: If copy, move, or resume verification fails.
        JournalError: If the journal is missing, invalid, or incompatible.
    """
    root = plan.root
    _require_workspace(root)
    effective_delete = delete_orphans and not plan.keep_orphans
    expected_hash = _plan_hash(plan, effective_delete)
    path = journal_path(root)

    if resume:
        journal = _load_journal(path, root, expected_hash)
    else:
        if path.exists():
            raise JournalError(
                f"An interrupted journal already exists at {path}; rerun with --resume"
            )
        _apply_directory_renames(plan.directory_renames)
        journal = _create_journal(
            plan,
            config_source=config_source,
            db_path=str(db_path) if db_path is not None else None,
            delete_orphans=effective_delete,
        )
        _ensure_output_roots(root)
        _write_journal(path, journal)

    if resume:
        _ensure_journal_units(journal, plan)
    applied = _apply_journal(journal, path, resume=resume)
    return ExecutionResult(
        copied=applied.copied,
        moved=applied.moved,
        deleted_orphans=applied.deleted_orphans,
        removed_directories=applied.removed_directories,
        remaining_directories=applied.remaining_directories,
    )


def resume_execution(root: str | Path) -> ExecutionResult:
    """Resume an interrupted run directly from its journal.

    Unlike :func:`execute_plan`, this does not require rediscovering sources or
    rebuilding a plan. It is the safe path after some units have already moved:
    the journal already records every remaining action and orphan decision.

    Args:
        root: Workspace root containing ``.piclab-organize/journal.json``.

    Returns:
        Counts of completed work and the source-directory cleanup result.

    Raises:
        CrossDeviceMoveError: If a move crosses filesystem boundaries.
        DestinationConflictError: If a destination unexpectedly exists.
        ExecutionError: If a source is missing or a filesystem operation fails.
        IntegrityError: If copy, move, or resume verification fails.
        JournalError: If the journal is missing, invalid, or incompatible.
    """
    workspace = Path(root).expanduser().resolve()
    _require_workspace(workspace)
    path = journal_path(workspace)
    journal = _read_journal(path, workspace)
    applied = _apply_journal(journal, path, resume=True)
    return ExecutionResult(
        copied=applied.copied,
        moved=applied.moved,
        deleted_orphans=applied.deleted_orphans,
        removed_directories=applied.removed_directories,
        remaining_directories=applied.remaining_directories,
    )


@dataclass(frozen=True, slots=True)
class _Applied:
    """Counts produced by the shared journal application loop."""

    copied: int
    moved: int
    deleted_orphans: int
    removed_directories: tuple[Path, ...]
    remaining_directories: tuple[Path, ...]


def _ensure_journal_units(journal: _Journal, plan: OrganizePlan) -> None:
    """Require a journal record for every planned unit."""
    for planned in plan.units:
        key = _unit_key(planned)
        if journal.unit(key) is None:
            raise JournalError(f"Journal is missing unit {key!r}")


def _apply_journal(journal: _Journal, path: Path, *, resume: bool) -> _Applied:
    """Apply pending journal units and clean up after success."""
    root = journal.root
    _ensure_output_roots(root)
    copied = 0
    moved = 0
    deleted = 0
    try:
        for record in journal.units:
            if record.status is JournalStatus.COMPLETED:
                continue
            unit_copied, unit_moved, unit_deleted = _execute_unit(
                record,
                delete_orphans=journal.delete_orphans,
                resume=resume,
                persist=lambda: _write_journal(path, journal),
            )
            copied += unit_copied
            moved += unit_moved
            deleted += unit_deleted
            record.status = JournalStatus.COMPLETED
            _write_journal(path, journal)

        removed, remaining = _cleanup_empty_directories(root)
        _delete_journal(path)
    except OrganizeError:
        raise
    except KeyboardInterrupt:
        raise
    except OSError as error:
        raise ExecutionError(str(error)) from error
    return _Applied(
        copied=copied,
        moved=moved,
        deleted_orphans=deleted,
        removed_directories=removed,
        remaining_directories=remaining,
    )


def _require_workspace(root: Path) -> None:
    """Validate that the workspace still exists as a directory."""
    if not root.exists():
        raise ExecutionError(f"Workspace does not exist: {root}")
    if not root.is_dir():
        raise ExecutionError(f"Workspace is not a directory: {root}")


def _apply_directory_renames(renames: Iterable[DirectoryRename]) -> None:
    """Rename planned day folders before any files are placed."""
    for rename in renames:
        source = rename.source
        destination = rename.destination
        if destination.exists():
            if source.exists():
                raise DestinationConflictError(f"Rename target already exists: {destination}")
            continue
        if not source.exists():
            raise ExecutionError(f"Rename source does not exist: {source}")
        try:
            _ = source.rename(destination)
        except OSError as error:
            if error.errno == errno.EXDEV:
                raise CrossDeviceMoveError(
                    f"Cross-device directory rename is not supported: {source} -> {destination}"
                ) from error
            raise ExecutionError(f"Cannot rename {source} to {destination}: {error}") from error


def _ensure_output_roots(root: Path) -> None:
    """Create the output roots and journal directory."""
    for directory in (
        root / "library",
        root / "collection",
        root / JOURNAL_DIRECTORY,
    ):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ExecutionError(f"Cannot create directory {directory}: {error}") from error


def _create_journal(
    plan: OrganizePlan,
    *,
    config_source: str | None,
    db_path: str | None,
    delete_orphans: bool,
) -> _Journal:
    """Create the initial journal from a plan and current source sizes."""
    now = _timestamp()
    units: list[_JournalUnit] = []
    for planned in plan.units:
        sizes = _source_sizes(planned.unit.files)
        actions: list[_JournalAction] = []
        for source, grouped in _group_actions(planned):
            size = sizes[source.path]
            actions.extend(
                _JournalAction(
                    source=source.path,
                    destination=action.destination,
                    kind=action.kind,
                    size=size,
                )
                for action in grouped
            )
        units.append(
            _JournalUnit(
                key=_unit_key(planned),
                sources=tuple(sorted(sizes.items(), key=lambda item: str(item[0]))),
                actions=actions,
                orphans=tuple(source.path for source in planned.orphan_sidecars),
            )
        )
    return _Journal(
        schema_version=JOURNAL_SCHEMA_VERSION,
        root=plan.root,
        config_source=config_source,
        db_path=db_path,
        plan_hash=_plan_hash(plan, delete_orphans),
        keep_orphans=plan.keep_orphans,
        delete_orphans=delete_orphans,
        created_at=now,
        updated_at=now,
        units=units,
    )


def _source_sizes(files: Iterable[SourceFile]) -> dict[Path, int]:
    """Return the current size of every source file."""
    sizes: dict[Path, int] = {}
    for source in files:
        try:
            sizes[source.path] = source.path.stat().st_size
        except OSError as error:
            raise ExecutionError(f"Cannot stat source file {source.path}: {error}") from error
    return sizes


def _group_actions(
    planned: PlannedUnit,
) -> tuple[tuple[SourceFile, tuple[PlanAction, ...]], ...]:
    """Group a unit's actions by source with copies before moves."""
    grouped: dict[SourceFile, list[PlanAction]] = defaultdict(list)
    for action in planned.actions:
        grouped[action.source].append(action)
    ordered: list[tuple[SourceFile, tuple[PlanAction, ...]]] = []
    for source in sorted(grouped, key=source_member_key):
        actions = sorted(
            grouped[source],
            key=lambda action: (
                0 if action.kind is ActionKind.COPY else 1,
                str(action.destination),
            ),
        )
        ordered.append((source, tuple(actions)))
    return tuple(ordered)


def _execute_unit(
    record: _JournalUnit,
    *,
    delete_orphans: bool,
    resume: bool,
    persist: Callable[[], None],
) -> tuple[int, int, int]:
    """Execute one unit's pending actions and orphan deletions."""
    copied = 0
    moved = 0
    deleted = 0
    for action in record.actions:
        if action.status is JournalStatus.COMPLETED:
            continue
        if action.destination.exists():
            if resume and _recognize_completed(action):
                persist()
                continue
            raise DestinationConflictError(
                f"Destination already exists and will not be overwritten: {action.destination}"
            )
        _verify_source(action)
        if action.kind is ActionKind.COPY:
            action.sha256 = _copy_verified(action.source, action.destination, action.size)
            copied += 1
        else:
            _move_file(action.source, action.destination, action.size)
            moved += 1
        action.status = JournalStatus.COMPLETED
        persist()

    if delete_orphans:
        for orphan in record.orphans:
            try:
                if orphan.exists():
                    orphan.unlink()
                    deleted += 1
            except OSError as error:
                raise ExecutionError(f"Cannot delete orphan sidecar {orphan}: {error}") from error

    return copied, moved, deleted


def _verify_source(action: _JournalAction) -> None:
    """Verify that a source still exists with its journaled size."""
    if not action.source.exists():
        raise JournalError(f"Source file disappeared: {action.source}")
    try:
        size = action.source.stat().st_size
    except OSError as error:
        raise ExecutionError(f"Cannot stat source file {action.source}: {error}") from error
    if size != action.size:
        raise ExecutionError(
            f"Source file changed size since planning: {action.source} ({action.size} -> {size})"
        )


def _recognize_completed(action: _JournalAction) -> bool:
    """Recognize a destination written by an interrupted earlier run."""
    if action.kind is ActionKind.COPY and action.source.exists():
        _verify_source(action)
        try:
            destination_size = action.destination.stat().st_size
        except OSError as error:
            raise IntegrityError(f"Cannot stat copy {action.destination}: {error}") from error
        if destination_size != action.size:
            raise IntegrityError(f"Existing copy has the wrong size: {action.destination}")
        source_hash = _sha256(action.source)
        destination_hash = _sha256(action.destination)
        if source_hash != destination_hash:
            raise IntegrityError(f"Existing copy does not match its source: {action.destination}")
        action.sha256 = destination_hash
        action.status = JournalStatus.COMPLETED
        return True

    if not action.source.exists():
        try:
            destination_size = action.destination.stat().st_size
        except OSError as error:
            raise IntegrityError(
                f"Cannot stat destination {action.destination}: {error}"
            ) from error
        if destination_size != action.size:
            raise IntegrityError(f"Completed destination has the wrong size: {action.destination}")
        action.status = JournalStatus.COMPLETED
        return True
    return False


def _copy_verified(source: Path, destination: Path, expected_size: int) -> str:
    """Copy a source to a temporary file, verify it, and place it atomically."""
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ExecutionError(f"Cannot create directory {destination.parent}: {error}") from error

    file_descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=TEMP_SUFFIX,
        dir=destination.parent,
    )
    temp = Path(temp_name)
    digest = hashlib.sha256()
    expected_hash: str | None = None
    try:
        with os.fdopen(file_descriptor, "wb") as target_fd:
            file_descriptor = -1
            with source.open("rb") as source_fd:
                while chunk := source_fd.read(COPY_CHUNK_SIZE):
                    digest.update(chunk)
                    _ = target_fd.write(chunk)
            target_fd.flush()
            os.fsync(target_fd.fileno())
        expected_hash = digest.hexdigest()
        if temp.stat().st_size != expected_size:
            raise IntegrityError(f"Copied file has the wrong size: {temp}")
        if _sha256(temp) != expected_hash:
            raise IntegrityError(f"Copied file failed SHA-256 verification: {temp}")
        if destination.exists():
            raise DestinationConflictError(
                f"Destination already exists and will not be overwritten: {destination}"
            )
        os.replace(temp, destination)
        _fsync_directory(destination.parent)
    except OSError as error:
        raise ExecutionError(f"Cannot copy {source} to {destination}: {error}") from error
    finally:
        if file_descriptor >= 0:
            os.close(file_descriptor)
        temp.unlink(missing_ok=True)
    return expected_hash


def _move_file(source: Path, destination: Path, expected_size: int) -> None:
    """Move a source with ``os.replace`` and verify the destination size."""
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ExecutionError(f"Cannot create directory {destination.parent}: {error}") from error
    if destination.exists():
        raise DestinationConflictError(
            f"Destination already exists and will not be overwritten: {destination}"
        )
    try:
        os.replace(source, destination)
    except OSError as error:
        if error.errno == errno.EXDEV:
            raise CrossDeviceMoveError(
                f"Cross-device move is not supported yet: {source} -> {destination}"
            ) from error
        raise ExecutionError(f"Cannot move {source} to {destination}: {error}") from error
    try:
        destination_size = destination.stat().st_size
    except OSError as error:
        raise IntegrityError(f"Cannot stat moved file {destination}: {error}") from error
    if destination_size != expected_size:
        raise IntegrityError(f"Moved file has the wrong size: {destination}")
    _fsync_directory(destination.parent)


def _sha256(path: Path) -> str:
    """Return the SHA-256 digest of a file."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as source:
            while chunk := source.read(COPY_CHUNK_SIZE):
                digest.update(chunk)
    except OSError as error:
        raise IntegrityError(f"Cannot read {path} for verification: {error}") from error
    return digest.hexdigest()


def _fsync_directory(directory: Path) -> None:
    """Best-effort fsync of a directory after a rename."""
    try:
        file_descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(file_descriptor)
    except OSError:
        pass
    finally:
        os.close(file_descriptor)


def _cleanup_empty_directories(root: Path) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """Remove empty source directories and report the ones that remain."""
    excluded = (
        root / "library",
        root / "collection",
        root / JOURNAL_DIRECTORY,
    )
    removed: list[Path] = []
    remaining: list[Path] = []
    for dirpath, _, _ in os.walk(root, topdown=False, followlinks=False):
        current = Path(dirpath)
        if current == root or _is_excluded(current, excluded):
            continue
        try:
            current.rmdir()
            removed.append(current)
        except OSError:
            remaining.append(current)
    return (
        tuple(sorted(removed, key=str)),
        tuple(sorted(remaining, key=str)),
    )


def _is_excluded(path: Path, excluded: Iterable[Path]) -> bool:
    """Return whether a path is an output root or the journal directory."""
    return any(path == item or path.is_relative_to(item) for item in excluded)


def _write_journal(path: Path, journal: _Journal) -> None:
    """Write the journal atomically with a temporary file and replace."""
    journal.updated_at = _timestamp()
    payload = _journal_to_json(journal)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=TEMP_SUFFIX,
            dir=path.parent,
        )
        temp = Path(temp_name)
    except OSError as error:
        raise JournalError(f"Cannot create journal temp file in {path.parent}: {error}") from error
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = -1
            json.dump(payload, handle, indent=2, sort_keys=True)
            _ = handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        _fsync_directory(path.parent)
    except OSError as error:
        raise JournalError(f"Cannot write journal {path}: {error}") from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temp.unlink(missing_ok=True)


def _delete_journal(path: Path) -> None:
    """Delete the journal and its directory after a successful run."""
    try:
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()
        except OSError:
            pass
    except OSError as error:
        raise JournalError(f"Cannot delete journal {path}: {error}") from error


def _load_journal(path: Path, root: Path, expected_hash: str) -> _Journal:
    """Load and validate a journal against a freshly built plan."""
    journal = _read_journal(path, root)
    if journal.plan_hash != expected_hash:
        raise JournalError("Journal plan does not match the current plan; refusing to resume")
    return journal


def _read_journal(path: Path, root: Path) -> _Journal:
    """Load, parse, and validate a journal for its workspace root."""
    if not path.is_file():
        raise JournalError(f"No journal to resume at {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise JournalError(f"Cannot read journal {path}: {error}") from error
    try:
        data = cast("object", json.loads(text))
    except json.JSONDecodeError as error:
        raise JournalError(f"Journal is not valid JSON: {path}") from error
    journal = _journal_from_json(data, path)
    if journal.root != root:
        raise JournalError(f"Journal belongs to {journal.root}, not the current workspace {root}")
    return journal


def _plan_hash(plan: OrganizePlan, delete_orphans: bool) -> str:
    """Return a stable SHA-256 digest for the executable parts of a plan."""
    payload: dict[str, object] = {
        "root": str(plan.root),
        "keep_orphans": plan.keep_orphans,
        "delete_orphans": delete_orphans,
        "units": [
            {
                "key": _unit_key(planned),
                "actions": sorted(
                    [
                        str(action.source.path),
                        str(action.destination),
                        action.kind.value,
                    ]
                    for action in planned.actions
                ),
                "orphans": sorted(str(source.path) for source in planned.orphan_sidecars),
                "left": sorted(str(source.path) for source in planned.left_in_place),
            }
            for planned in plan.units
        ],
        "unknown": sorted(str(path) for path in plan.unknown_files),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _unit_key(planned: PlannedUnit) -> str:
    """Return a stable diagnostic key for a planned unit."""
    return f"{planned.unit.parent}::{planned.unit.source_stem}"


def _timestamp() -> str:
    """Return an ISO-8601 UTC timestamp for journal diagnostics."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def _journal_to_json(journal: _Journal) -> dict[str, object]:
    """Serialize a journal to JSON-compatible values."""
    return {
        "schema_version": journal.schema_version,
        "root": str(journal.root),
        "config_source": journal.config_source,
        "db_path": journal.db_path,
        "plan_hash": journal.plan_hash,
        "keep_orphans": journal.keep_orphans,
        "delete_orphans": journal.delete_orphans,
        "created_at": journal.created_at,
        "updated_at": journal.updated_at,
        "units": [
            {
                "key": unit.key,
                "status": unit.status.value,
                "sources": [{"path": str(path), "size": size} for path, size in unit.sources],
                "actions": [
                    {
                        "source": str(action.source),
                        "destination": str(action.destination),
                        "kind": action.kind.value,
                        "size": action.size,
                        "status": action.status.value,
                        "sha256": action.sha256,
                    }
                    for action in unit.actions
                ],
                "orphans": [str(path) for path in unit.orphans],
            }
            for unit in journal.units
        ],
    }


def _journal_from_json(data: object, path: Path) -> _Journal:
    """Deserialize and validate a journal payload."""
    payload = _as_mapping(data, path, "root")
    schema_version = _as_int(payload.get("schema_version"), path, "schema_version")
    if schema_version != JOURNAL_SCHEMA_VERSION:
        message = (
            f"Unsupported journal schema {schema_version} in {path}; "
            f"expected {JOURNAL_SCHEMA_VERSION}"
        )
        raise JournalError(message)
    root = Path(_as_str(payload.get("root"), path, "root"))
    units_data = _as_list(payload.get("units"), path, "units")
    units = [_unit_from_json(item, path) for item in units_data]
    return _Journal(
        schema_version=schema_version,
        root=root,
        config_source=_as_optional_str(payload.get("config_source"), path, "config_source"),
        db_path=_as_optional_str(payload.get("db_path"), path, "db_path"),
        plan_hash=_as_str(payload.get("plan_hash"), path, "plan_hash"),
        keep_orphans=_as_bool(payload.get("keep_orphans"), path, "keep_orphans"),
        delete_orphans=_as_bool(payload.get("delete_orphans"), path, "delete_orphans"),
        created_at=_as_str(payload.get("created_at"), path, "created_at"),
        updated_at=_as_str(payload.get("updated_at"), path, "updated_at"),
        units=units,
    )


def _unit_from_json(data: object, path: Path) -> _JournalUnit:
    """Deserialize one journal unit."""
    payload = _as_mapping(data, path, "unit")
    sources_data = _as_list(payload.get("sources"), path, "unit.sources")
    sources: list[tuple[Path, int]] = []
    for item in sources_data:
        source = _as_mapping(item, path, "unit.source")
        sources.append(
            (
                Path(_as_str(source.get("path"), path, "unit.source.path")),
                _as_int(source.get("size"), path, "unit.source.size"),
            )
        )
    actions_data = _as_list(payload.get("actions"), path, "unit.actions")
    orphans_data = _as_list(payload.get("orphans"), path, "unit.orphans")
    try:
        status = JournalStatus(_as_str(payload.get("status"), path, "unit.status"))
    except ValueError as error:
        raise JournalError(f"Invalid journal unit status in {path}") from error
    return _JournalUnit(
        key=_as_str(payload.get("key"), path, "unit.key"),
        sources=tuple(sources),
        actions=[_action_from_json(item, path) for item in actions_data],
        orphans=tuple(Path(_as_str(item, path, "unit.orphan")) for item in orphans_data),
        status=status,
    )


def _action_from_json(data: object, path: Path) -> _JournalAction:
    """Deserialize one journal action."""
    payload = _as_mapping(data, path, "action")
    try:
        kind = ActionKind(_as_str(payload.get("kind"), path, "action.kind"))
        status = JournalStatus(_as_str(payload.get("status"), path, "action.status"))
    except ValueError as error:
        raise JournalError(f"Invalid journal action in {path}") from error
    return _JournalAction(
        source=Path(_as_str(payload.get("source"), path, "action.source")),
        destination=Path(_as_str(payload.get("destination"), path, "action.destination")),
        kind=kind,
        size=_as_int(payload.get("size"), path, "action.size"),
        status=status,
        sha256=_as_optional_str(payload.get("sha256"), path, "action.sha256"),
    )


def _as_mapping(value: object, path: Path, context: str) -> dict[str, object]:
    """Require a JSON object."""
    if not isinstance(value, dict):
        raise JournalError(f"Invalid journal {path}: {context} must be an object")
    return cast("dict[str, object]", value)


def _as_list(value: object, path: Path, context: str) -> list[object]:
    """Require a JSON array."""
    if not isinstance(value, list):
        raise JournalError(f"Invalid journal {path}: {context} must be an array")
    return cast("list[object]", value)


def _as_str(value: object, path: Path, context: str) -> str:
    """Require a JSON string."""
    if not isinstance(value, str):
        raise JournalError(f"Invalid journal {path}: {context} must be a string")
    return value


def _as_optional_str(value: object, path: Path, context: str) -> str | None:
    """Require a JSON string or null."""
    if value is None:
        return None
    return _as_str(value, path, context)


def _as_int(value: object, path: Path, context: str) -> int:
    """Require a JSON integer (not a boolean)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise JournalError(f"Invalid journal {path}: {context} must be an integer")
    return value


def _as_bool(value: object, path: Path, context: str) -> bool:
    """Require a JSON boolean."""
    if not isinstance(value, bool):
        raise JournalError(f"Invalid journal {path}: {context} must be a boolean")
    return value
