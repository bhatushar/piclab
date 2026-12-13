"""Move journal: durable, atomically replaced recovery state.

The journal lives on the destination filesystem so a source disconnect never
takes the recovery record with it. It records the exact step reached for every
entry, which lets ``--resume`` finish a run and ``--revert`` reverse it.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final, cast

from . import fsops
from .errors import ActiveJournalError, ExecutionError, JournalError, LockError
from .models import EntryKind, MovePlan, VerifyMode

JOURNAL_DIRECTORY: Final[str] = ".piclab-move"
"""Tool state directory created directly below the destination root."""

JOURNAL_FILENAME: Final[str] = "journal.json"
"""Journal filename inside the tool state directory."""

STAGING_DIRECTORY: Final[str] = "staging"
"""Directory holding verified copies waiting to be committed."""

LOCK_FILENAME: Final[str] = "lock"
"""Recovery lock filename inside the tool state directory."""

JOURNAL_SCHEMA_VERSION: Final[int] = 1
"""Version of the serialized journal format."""


class EntryStatus(StrEnum):
    """Lifecycle of one journal entry."""

    PLANNED = "planned"
    STAGED = "staged"
    PLACED = "placed"
    DONE = "done"


@dataclass(slots=True)
class JournalEntry:
    """One source entry and the step reached during execution."""

    relative: Path
    kind: EntryKind
    size: int
    mtime_ns: int
    mode: int
    device: int
    inode: int
    link_target: str | None = None
    stage: str | None = None
    sha256: str | None = None
    status: EntryStatus = EntryStatus.PLANNED


@dataclass(slots=True)
class MoveJournal:
    """In-memory journal that serializes to ``journal.json``."""

    schema_version: int
    source: Path
    destination: Path
    source_device: int
    destination_device: int
    verify: VerifyMode
    plan_hash: str
    created_at: str
    updated_at: str
    entries: list[JournalEntry] = field(default_factory=list[JournalEntry])
    created_directories: list[Path] = field(default_factory=list[Path])


def journal_directory(destination: Path) -> Path:
    """Return the tool state directory below a destination root."""
    return destination / JOURNAL_DIRECTORY


def journal_path(destination: Path) -> Path:
    """Return the journal file path below a destination root."""
    return journal_directory(destination) / JOURNAL_FILENAME


def staging_directory(destination: Path) -> Path:
    """Return the staging directory below a destination root."""
    return journal_directory(destination) / STAGING_DIRECTORY


def staging_path(destination: Path, stage: str) -> Path:
    """Return the staging path for one entry."""
    return staging_directory(destination) / stage


def lock_path(destination: Path) -> Path:
    """Return the recovery lock path below a destination root."""
    return journal_directory(destination) / LOCK_FILENAME


def journal_exists(destination: Path) -> bool:
    """Return whether a journal file exists for a destination."""
    return journal_path(destination).is_file()


def stage_name(index: int) -> str:
    """Return the deterministic staging filename for an entry index."""
    return f"{index:06d}"


def build_journal(plan: MovePlan) -> MoveJournal:
    """Create the initial journal from a ready plan.

    Args:
        plan: Verified, read-only move plan.

    Returns:
        A journal whose entries are all ``planned``.
    """
    timestamp = _timestamp()
    return MoveJournal(
        schema_version=JOURNAL_SCHEMA_VERSION,
        source=plan.source,
        destination=plan.destination,
        source_device=plan.source_device,
        destination_device=plan.destination_device,
        verify=plan.options.verify,
        plan_hash=plan_hash(plan),
        created_at=timestamp,
        updated_at=timestamp,
        entries=[
            JournalEntry(
                relative=entry.relative,
                kind=entry.kind,
                size=entry.size,
                mtime_ns=entry.mtime_ns,
                mode=entry.mode,
                device=entry.device,
                inode=entry.inode,
                link_target=entry.link_target,
            )
            for entry in plan.entries
        ],
    )


def plan_hash(plan: MovePlan) -> str:
    """Return a stable digest for the executable parts of a plan."""
    payload: dict[str, object] = {
        "source": str(plan.source),
        "destination": str(plan.destination),
        "verify": plan.options.verify.value,
        "entries": [
            _entry_fingerprint(entry.relative, entry.kind, entry.size, entry.mtime_ns, entry.mode)
            for entry in plan.entries
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def acquire_journal_directory(destination: Path) -> None:
    """Create the tool state directory as an atomic fresh-run lock.

    Args:
        destination: Destination root.

    Raises:
        ActiveJournalError: If the directory already exists.
        ExecutionError: If the directory cannot be created.
    """
    directory = journal_directory(destination)
    try:
        directory.mkdir()
    except FileExistsError as error:
        message = (
            f"An interrupted or concurrent run already uses {directory}; "
            "rerun with --resume or --revert"
        )
        raise ActiveJournalError(message) from error
    except OSError as error:
        raise ExecutionError(f"Cannot create {directory}: {error}") from error


@contextmanager
def hold_lock(destination: Path) -> Generator[None]:
    """Hold the recovery lock for ``--resume`` or ``--revert``.

    Args:
        destination: Destination root containing the journal.

    Yields:
        ``None`` while the lock is held.

    Raises:
        LockError: If another live process holds the lock.
    """
    path = lock_path(destination)
    if not path.parent.is_dir():
        raise JournalError(f"No journal to recover at {journal_path(destination)}")
    _create_lock(path)
    try:
        yield
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def write_journal(destination: Path, journal: MoveJournal) -> None:
    """Write the journal atomically with a temporary file and replace.

    Args:
        destination: Destination root owning the journal.
        journal: Journal state to persist.

    Raises:
        JournalError: If the journal cannot be written.
    """
    journal.updated_at = _timestamp()
    payload = _journal_to_json(journal)
    path = journal_path(destination)
    descriptor = -1
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".piclab-tmp",
            dir=path.parent,
        )
        temp = Path(name)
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
        fsops.fsync_directory(path.parent)
    except OSError as error:
        raise JournalError(f"Cannot write journal {path}: {error}") from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temp.unlink(missing_ok=True)


def read_journal(destination: Path) -> MoveJournal:
    """Load and validate the journal for a destination.

    Args:
        destination: Destination root owning the journal.

    Returns:
        The parsed journal.

    Raises:
        JournalError: If the journal is missing or invalid.
    """
    path = journal_path(destination)
    if not path.is_file():
        raise JournalError(f"No journal to recover at {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise JournalError(f"Cannot read journal {path}: {error}") from error
    try:
        data = cast("object", json.loads(text))
    except json.JSONDecodeError as error:
        raise JournalError(f"Journal is not valid JSON: {path}") from error
    return _journal_from_json(data, path, destination)


def remove_journal(destination: Path) -> None:
    """Remove the journal, lock, staging area, and state directory.

    Args:
        destination: Destination root owning the journal.

    Raises:
        ExecutionError: If the staging area cannot be removed.
        JournalError: If the journal files or state directory cannot be removed.
    """
    directory = journal_directory(destination)
    fsops.remove_directory(staging_directory(destination))
    path = journal_path(destination)
    try:
        path.unlink(missing_ok=True)
        lock_path(destination).unlink(missing_ok=True)
    except OSError as error:
        raise JournalError(f"Cannot remove journal {path}: {error}") from error
    if not directory.exists():
        return
    try:
        directory.rmdir()
    except OSError as error:
        raise JournalError(f"Cannot remove journal directory {directory}: {error}") from error


def _entry_fingerprint(
    relative: Path,
    kind: EntryKind,
    size: int,
    mtime_ns: int,
    mode: int,
) -> list[object]:
    """Return the stable identity fields for one entry."""
    return [str(relative), kind.value, size, mtime_ns, mode]


def _timestamp() -> str:
    """Return an ISO-8601 UTC timestamp for journal diagnostics."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def _create_lock(path: Path) -> None:
    """Create an exclusive recovery lock with a stale-lock check."""
    payload = json.dumps(
        {
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "created_at": _timestamp(),
        }
    )
    for attempt in range(2):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as error:
            if attempt == 0 and _stale_lock(path):
                path.unlink(missing_ok=True)
                continue
            raise LockError(
                f"Another run holds the recovery lock {path}; retry after it finishes"
            ) from error
        except OSError as error:
            raise LockError(f"Cannot create recovery lock {path}: {error}") from error
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                _ = handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as error:
            path.unlink(missing_ok=True)
            raise LockError(f"Cannot write recovery lock {path}: {error}") from error
        return


def _stale_lock(path: Path) -> bool:
    """Return whether a lock belongs to a dead local process."""
    try:
        payload = cast("object", json.loads(path.read_text(encoding="utf-8")))
    except OSError, json.JSONDecodeError:
        return False
    if not isinstance(payload, dict):
        return False
    data = cast("dict[str, object]", payload)
    pid = data.get("pid")
    host = data.get("host")
    if not isinstance(pid, int) or isinstance(pid, bool) or host != socket.gethostname():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _journal_to_json(journal: MoveJournal) -> dict[str, object]:
    """Serialize a journal to JSON-compatible values."""
    return {
        "schema_version": journal.schema_version,
        "source": str(journal.source),
        "destination": str(journal.destination),
        "source_device": journal.source_device,
        "destination_device": journal.destination_device,
        "verify": journal.verify.value,
        "plan_hash": journal.plan_hash,
        "created_at": journal.created_at,
        "updated_at": journal.updated_at,
        "created_directories": [str(path) for path in journal.created_directories],
        "entries": [
            {
                "relative": str(entry.relative),
                "kind": entry.kind.value,
                "size": entry.size,
                "mtime_ns": entry.mtime_ns,
                "mode": entry.mode,
                "device": entry.device,
                "inode": entry.inode,
                "link_target": entry.link_target,
                "stage": entry.stage,
                "sha256": entry.sha256,
                "status": entry.status.value,
            }
            for entry in journal.entries
        ],
    }


def _journal_from_json(data: object, path: Path, destination: Path) -> MoveJournal:
    """Deserialize and validate a journal payload."""
    payload = _as_mapping(data, path, "root")
    schema_version = _as_int(payload.get("schema_version"), path, "schema_version")
    if schema_version != JOURNAL_SCHEMA_VERSION:
        message = (
            f"Unsupported journal schema {schema_version} in {path}; "
            f"expected {JOURNAL_SCHEMA_VERSION}"
        )
        raise JournalError(message)
    source = Path(_as_str(payload.get("source"), path, "source"))
    recorded_destination = Path(_as_str(payload.get("destination"), path, "destination"))
    if recorded_destination != destination:
        raise JournalError(
            f"Journal belongs to {recorded_destination}, not the destination {destination}"
        )
    try:
        verify = VerifyMode(_as_str(payload.get("verify"), path, "verify"))
    except ValueError as error:
        raise JournalError(f"Invalid journal verify mode in {path}") from error
    entries_data = _as_list(payload.get("entries"), path, "entries")
    created_data = _as_list(payload.get("created_directories"), path, "created_directories")
    return MoveJournal(
        schema_version=schema_version,
        source=source,
        destination=recorded_destination,
        source_device=_as_int(payload.get("source_device"), path, "source_device"),
        destination_device=_as_int(payload.get("destination_device"), path, "destination_device"),
        verify=verify,
        plan_hash=_as_str(payload.get("plan_hash"), path, "plan_hash"),
        created_at=_as_str(payload.get("created_at"), path, "created_at"),
        updated_at=_as_str(payload.get("updated_at"), path, "updated_at"),
        created_directories=[
            _as_relative_path(item, path, "created_directories[]") for item in created_data
        ],
        entries=[_entry_from_json(item, path) for item in entries_data],
    )


def _entry_from_json(data: object, path: Path) -> JournalEntry:
    """Deserialize one journal entry."""
    payload = _as_mapping(data, path, "entry")
    try:
        kind = EntryKind(_as_str(payload.get("kind"), path, "entry.kind"))
        status = EntryStatus(_as_str(payload.get("status"), path, "entry.status"))
    except ValueError as error:
        raise JournalError(f"Invalid journal entry in {path}") from error
    return JournalEntry(
        relative=_as_relative_path(payload.get("relative"), path, "entry.relative"),
        kind=kind,
        size=_as_int(payload.get("size"), path, "entry.size"),
        mtime_ns=_as_int(payload.get("mtime_ns"), path, "entry.mtime_ns"),
        mode=_as_int(payload.get("mode"), path, "entry.mode"),
        device=_as_int(payload.get("device"), path, "entry.device"),
        inode=_as_int(payload.get("inode"), path, "entry.inode"),
        link_target=_as_optional_str(payload.get("link_target"), path, "entry.link_target"),
        stage=_as_optional_stage(payload.get("stage"), path),
        sha256=_as_optional_str(payload.get("sha256"), path, "entry.sha256"),
        status=status,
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


def _as_optional_stage(value: object, path: Path) -> str | None:
    """Require a single staging filename or null."""
    stage = _as_optional_str(value, path, "entry.stage")
    if stage is None:
        return None
    candidate = Path(stage)
    if candidate.name != stage or stage in {"", ".", ".."}:
        raise JournalError(f"Invalid journal {path}: entry.stage must be one filename")
    return stage


def _as_relative_path(value: object, path: Path, context: str) -> Path:
    """Require a non-empty relative path that cannot escape its root."""
    relative = Path(_as_str(value, path, context))
    if relative.is_absolute() or ".." in relative.parts or relative == Path():
        raise JournalError(f"Invalid journal {path}: {context} must stay below the root")
    return relative
