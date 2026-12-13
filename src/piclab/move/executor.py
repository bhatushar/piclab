"""Apply, resume, and revert a move with a durable journal.

The executor owns every filesystem mutation. Cross-device entries are copied to
a hidden staging area, fsynced, and verified before a final filename appears.
Same-device entries are renamed atomically. A source is only deleted after its
destination copy is durable and verified.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from . import fsops
from .errors import (
    DestinationConflictError,
    ExecutionError,
    IntegrityError,
    JournalError,
    MoveError,
    SourceChangedError,
    SourceUnavailableError,
)
from .journal import (
    EntryStatus,
    JournalEntry,
    MoveJournal,
    acquire_journal_directory,
    build_journal,
    hold_lock,
    journal_exists,
    journal_path,
    read_journal,
    remove_journal,
    stage_name,
    staging_directory,
    staging_path,
    write_journal,
)
from .models import EntryKind, MovePlan, MoveResult, VerifyMode


@dataclass(frozen=True, slots=True)
class _Counts:
    """Work performed by the shared commit loop."""

    moved: int
    copied: int
    symlinks: int
    bytes_moved: int


def execute_move(plan: MovePlan) -> MoveResult:
    """Apply a ready plan from a fresh run.

    Args:
        plan: Read-only plan produced by :func:`piclab.move.discovery.plan_move`.

    Returns:
        Counts, warnings, and source-directory cleanup information.

    Raises:
        ActiveJournalError: If the destination already owns a journal.
        DestinationConflictError: If a destination path appears unexpectedly.
        ExecutionError: If a filesystem operation fails.
        IntegrityError: If verification fails.
        SourceChangedError: If a source entry changed after planning.
        SourceUnavailableError: If a source cannot be read.
    """
    if plan.issues:
        raise ExecutionError("Plan has blocking issues; nothing was moved")
    _require_directory(plan.source, "Source")
    _require_directory(plan.destination, "Destination")
    if fsops.device_of(plan.source) != plan.source_device:
        raise SourceChangedError("Source filesystem changed since planning")
    if fsops.device_of(plan.destination) != plan.destination_device:
        raise SourceChangedError("Destination filesystem changed since planning")
    acquire_journal_directory(plan.destination)
    journal = build_journal(plan)
    try:
        write_journal(plan.destination, journal)
    except JournalError:
        # Nothing has been staged or moved yet, so an unreadable journal state
        # would only block the next run. Cleanup is best-effort.
        try:
            remove_journal(plan.destination)
        except MoveError:
            pass
        raise
    # From here on, any failure keeps the journal and every source intact.
    warnings = _prepare(journal)
    counts = _commit(journal)
    removed, remaining = _finalize(journal)
    result = MoveResult(
        entries_moved=counts.moved,
        entries_copied=counts.copied,
        symlinks_moved=counts.symlinks,
        directories_created=len(journal.created_directories),
        source_directories_removed=len(removed),
        remaining_source_directories=remaining,
        bytes_moved=counts.bytes_moved,
        warnings=warnings,
    )
    remove_journal(plan.destination)
    return result


def resume_move(source: str | Path, destination: str | Path) -> MoveResult:
    """Continue an interrupted run from its journal.

    Args:
        source: Source root recorded in the journal.
        destination: Destination root containing the journal.

    Returns:
        Counts, warnings, and source-directory cleanup information.

    Raises:
        JournalError: If the journal is missing, invalid, or belongs elsewhere.
        LockError: If another recovery process holds the lock.
        MoveError: If verification or a filesystem operation fails.
    """
    src = _resolve(source)
    dst = _resolve(destination)
    _require_directory(src, "Source")
    _require_directory(dst, "Destination")
    if not journal_exists(dst):
        raise JournalError(f"No journal to resume at {journal_path(dst)}")
    with hold_lock(dst):
        journal = read_journal(dst)
        _validate_journal(journal, src, dst)
        warnings = _prepare(journal)
        counts = _commit(journal)
        removed, remaining = _finalize(journal)
        result = MoveResult(
            entries_moved=counts.moved,
            entries_copied=counts.copied,
            symlinks_moved=counts.symlinks,
            directories_created=len(journal.created_directories),
            source_directories_removed=len(removed),
            remaining_source_directories=remaining,
            bytes_moved=counts.bytes_moved,
            warnings=warnings,
            entries_reverted=0,
        )
        remove_journal(dst)
        return result


def revert_move(source: str | Path, destination: str | Path) -> MoveResult:
    """Reverse a run that has a journal, restoring the source tree.

    Args:
        source: Source root recorded in the journal.
        destination: Destination root containing the journal.

    Returns:
        Counts describing restored entries and removed destination directories.

    Raises:
        JournalError: If the journal is missing, invalid, or belongs elsewhere.
        LockError: If another recovery process holds the lock.
        MoveError: If verification or a filesystem operation fails.
    """
    src = _resolve(source)
    dst = _resolve(destination)
    _require_directory(src, "Source")
    _require_directory(dst, "Destination")
    if not journal_exists(dst):
        raise JournalError(f"No journal to revert at {journal_path(dst)}")
    with hold_lock(dst):
        journal = read_journal(dst)
        _validate_journal(journal, src, dst)
        reverted, copied, symlinks, bytes_restored = _revert_entries(journal)
        removed_directories = _remove_created_directories(journal)
        result = MoveResult(
            entries_moved=0,
            entries_copied=copied,
            symlinks_moved=symlinks,
            directories_created=0,
            source_directories_removed=0,
            remaining_source_directories=(),
            bytes_moved=bytes_restored,
            warnings=(),
            entries_reverted=reverted,
            destination_directories_removed=removed_directories,
        )
        remove_journal(dst)
        return result


def _prepare(journal: MoveJournal) -> tuple[str, ...]:
    """Stage every cross-device entry that is not staged yet."""
    directory = staging_directory(journal.destination)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ExecutionError(f"Cannot create staging directory {directory}: {error}") from error

    warnings: list[str] = []
    for index, entry in enumerate(journal.entries):
        if entry.kind is EntryKind.DIRECTORY:
            continue
        if entry.device == journal.destination_device:
            continue
        if entry.status is EntryStatus.STAGED:
            _verify_staged(journal, entry)
            continue
        if entry.status in {EntryStatus.PLACED, EntryStatus.DONE}:
            continue
        source_path = journal.source / entry.relative
        _verify_source(entry, source_path)
        stage = stage_name(index)
        entry.stage = stage
        if entry.kind is EntryKind.SYMLINK:
            _stage_symlink(journal, entry)
        else:
            digest, entry_warnings = _stage_file(journal, entry, source_path)
            entry.sha256 = digest
            warnings.extend(entry_warnings)
        entry.status = EntryStatus.STAGED
        write_journal(journal.destination, journal)
    return tuple(dict.fromkeys(warnings))


def _stage_file(
    journal: MoveJournal,
    entry: JournalEntry,
    source_path: Path,
) -> tuple[str, tuple[str, ...]]:
    """Copy one file into staging and return its digest and warnings."""
    directory = staging_directory(journal.destination)
    if entry.stage is None:
        raise IntegrityError(f"Missing staging name for {entry.relative}")
    temp, digest = fsops.copy_verified_to(
        directory,
        source_path,
        expected_size=entry.size,
        verify=journal.verify,
        name_hint=entry.stage,
    )
    try:
        fsops.apply_metadata(temp, mode=entry.mode, mtime_ns=entry.mtime_ns)
        warnings = fsops.copy_extended_attributes(source_path, temp)
        fsops.move_replace(temp, staging_path(journal.destination, entry.stage))
    finally:
        temp.unlink(missing_ok=True)
    fsops.fsync_directory(directory)
    return digest, warnings


def _stage_symlink(
    journal: MoveJournal,
    entry: JournalEntry,
) -> None:
    """Recreate one symlink in staging after confirming its target."""
    if entry.stage is None or entry.link_target is None:
        raise IntegrityError(f"Missing staging data for symlink {entry.relative}")
    directory = staging_directory(journal.destination)
    destination = staging_path(journal.destination, entry.stage)
    temp = directory / f".{entry.stage}.piclab-tmp"
    temp.unlink(missing_ok=True)
    try:
        try:
            os.symlink(entry.link_target, temp)
        except OSError as error:
            raise ExecutionError(f"Cannot create symlink {temp}: {error}") from error
        try:
            current = os.readlink(temp)
        except OSError as error:
            raise IntegrityError(f"Cannot read staged symlink {temp}: {error}") from error
        if current != entry.link_target:
            raise IntegrityError(f"Staged symlink target changed: {temp}")
        fsops.move_replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)
    fsops.fsync_directory(directory)


def _commit(journal: MoveJournal) -> _Counts:
    """Place every staged or renamed entry and remove committed sources."""
    _create_directories(journal)
    moved = 0
    copied = 0
    symlinks = 0
    bytes_moved = 0
    for entry in journal.entries:
        if entry.kind is EntryKind.DIRECTORY:
            continue
        if entry.status is EntryStatus.DONE:
            _verify_done(journal, entry)
            continue
        _commit_entry(journal, entry)
        moved += 1
        if entry.kind is EntryKind.FILE:
            bytes_moved += entry.size
        if entry.device != journal.destination_device:
            copied += 1
        if entry.kind is EntryKind.SYMLINK:
            symlinks += 1
    _apply_created_directory_metadata(journal)
    return _Counts(moved=moved, copied=copied, symlinks=symlinks, bytes_moved=bytes_moved)


def _create_directories(journal: MoveJournal) -> None:
    """Create planned destination directories, parents first."""
    directories = sorted(
        (entry for entry in journal.entries if entry.kind is EntryKind.DIRECTORY),
        key=lambda entry: (len(entry.relative.parts), entry.relative.as_posix()),
    )
    for entry in directories:
        target = journal.destination / entry.relative
        if fsops.exists(target):
            if target.is_symlink() or not target.is_dir():
                raise DestinationConflictError(f"Destination directory path is occupied: {target}")
            continue
        try:
            target.mkdir()
        except OSError as error:
            raise ExecutionError(f"Cannot create directory {target}: {error}") from error
        journal.created_directories.append(entry.relative)
        write_journal(journal.destination, journal)
        fsops.fsync_directory(target.parent)


def _commit_entry(journal: MoveJournal, entry: JournalEntry) -> None:
    """Commit one file or symlink according to its journal status."""
    if entry.status is EntryStatus.PLACED:
        _finish_placed(journal, entry)
        return
    source_path = journal.source / entry.relative
    target = journal.destination / entry.relative
    if entry.device == journal.destination_device:
        _commit_renamed(journal, entry, source_path, target)
    else:
        _commit_copied(journal, entry, target)


def _commit_renamed(
    journal: MoveJournal,
    entry: JournalEntry,
    source_path: Path,
    target: Path,
) -> None:
    """Move a same-device entry with one atomic rename."""
    if fsops.exists(target):
        if fsops.exists(source_path):
            raise DestinationConflictError(
                f"Destination already exists and will not be overwritten: {target}"
            )
        if not _matches_identity(entry, target):
            raise DestinationConflictError(
                f"Destination exists but is not the recorded source: {target}"
            )
        entry.status = EntryStatus.DONE
        write_journal(journal.destination, journal)
        return
    _verify_source(entry, source_path)
    fsops.move_replace(source_path, target)
    fsops.fsync_directory(target.parent)
    entry.status = EntryStatus.DONE
    write_journal(journal.destination, journal)


def _commit_copied(
    journal: MoveJournal,
    entry: JournalEntry,
    target: Path,
) -> None:
    """Place a staged cross-device copy, then remove the source."""
    if entry.stage is None:
        raise IntegrityError(f"Cross-device entry was not staged: {entry.relative}")
    if fsops.exists(target):
        if not _matches_staged(journal, entry, target):
            raise DestinationConflictError(
                f"Destination already exists and will not be overwritten: {target}"
            )
        entry.status = EntryStatus.PLACED
        write_journal(journal.destination, journal)
    else:
        _verify_staged(journal, entry)
        fsops.move_replace(staging_path(journal.destination, entry.stage), target)
        fsops.fsync_directory(target.parent)
        entry.status = EntryStatus.PLACED
        write_journal(journal.destination, journal)
    _finish_placed(journal, entry)


def _finish_placed(journal: MoveJournal, entry: JournalEntry) -> None:
    """Verify a placed destination, remove its source, and mark the entry done."""
    target = journal.destination / entry.relative
    if not fsops.exists(target):
        raise IntegrityError(f"Placed destination is missing: {target}")
    if not _matches_placed(journal, entry, target):
        raise IntegrityError(f"Placed destination does not match its source: {target}")
    source_path = journal.source / entry.relative
    if fsops.exists(source_path):
        _verify_source(entry, source_path)
        try:
            source_path.unlink()
        except OSError as error:
            raise ExecutionError(f"Cannot remove source {source_path}: {error}") from error
        fsops.fsync_directory(source_path.parent)
    entry.status = EntryStatus.DONE
    write_journal(journal.destination, journal)


def _verify_source(entry: JournalEntry, path: Path) -> None:
    """Require a source entry to still match its journal record."""
    try:
        details = path.lstat()
    except FileNotFoundError as error:
        raise SourceChangedError(f"Source entry disappeared: {path}") from error
    except OSError as error:
        raise SourceUnavailableError(f"Cannot stat source {path}: {error}") from error

    if entry.kind is EntryKind.SYMLINK:
        if not stat.S_ISLNK(details.st_mode):
            raise SourceChangedError(f"Source is no longer a symlink: {path}")
        try:
            target = os.readlink(path)
        except OSError as error:
            raise SourceUnavailableError(f"Cannot read symlink {path}: {error}") from error
        if target != entry.link_target:
            raise SourceChangedError(f"Symlink target changed since planning: {path}")
        return

    if details.st_mtime_ns != entry.mtime_ns:
        raise SourceChangedError(f"Source modification time changed since planning: {path}")
    if not stat.S_ISREG(details.st_mode):
        raise SourceChangedError(f"Source is no longer a regular file: {path}")
    if details.st_size != entry.size:
        raise SourceChangedError(
            f"Source size changed since planning: {path} ({entry.size} -> {details.st_size})"
        )


def _verify_staged(journal: MoveJournal, entry: JournalEntry) -> None:
    """Require a staged copy to exist and match its journal record."""
    if entry.stage is None:
        raise IntegrityError(f"Missing staging name for {entry.relative}")
    path = staging_path(journal.destination, entry.stage)
    if not fsops.exists(path):
        target = journal.destination / entry.relative
        if fsops.exists(target) and _matches_staged(journal, entry, target):
            entry.status = EntryStatus.PLACED
            write_journal(journal.destination, journal)
            return
        raise IntegrityError(f"Staged copy is missing: {path}")
    if entry.kind is EntryKind.SYMLINK:
        try:
            target = os.readlink(path)
        except OSError as error:
            raise IntegrityError(f"Cannot read staged symlink {path}: {error}") from error
        if target != entry.link_target:
            raise IntegrityError(f"Staged symlink target changed: {path}")
        return
    try:
        size = path.lstat().st_size
    except OSError as error:
        raise IntegrityError(f"Cannot stat staged copy {path}: {error}") from error
    if size != entry.size:
        raise IntegrityError(f"Staged copy has the wrong size: {path}")
    if (
        journal.verify is VerifyMode.HASH
        and entry.sha256 is not None
        and fsops.sha256_file(path) != entry.sha256
    ):
        raise IntegrityError(f"Staged copy failed SHA-256 verification: {path}")


def _verify_done(journal: MoveJournal, entry: JournalEntry) -> None:
    """Require a completed entry to still be present at its destination."""
    target = journal.destination / entry.relative
    if not _matches_placed(journal, entry, target):
        raise IntegrityError(f"Completed destination is missing or changed: {target}")


def _matches_identity(entry: JournalEntry, path: Path) -> bool:
    """Return whether a path is the recorded inode for a same-device entry."""
    return fsops.identity_matches(
        path,
        device=entry.device,
        inode=entry.inode,
        size=entry.size,
    )


def _matches_staged(journal: MoveJournal, entry: JournalEntry, path: Path) -> bool:
    """Return whether a destination holds the verified staged bytes."""
    if entry.kind is EntryKind.SYMLINK:
        try:
            return os.readlink(path) == entry.link_target
        except OSError:
            return False
    try:
        size = path.lstat().st_size
    except OSError:
        return False
    if size != entry.size:
        return False
    if entry.sha256 is None:
        return False
    if journal.verify is VerifyMode.HASH:
        return fsops.sha256_file(path) == entry.sha256
    return True


def _matches_placed(journal: MoveJournal, entry: JournalEntry, path: Path) -> bool:
    """Return whether a path matches the recorded committed entry."""
    if entry.device == journal.destination_device:
        return _matches_identity(entry, path)
    return _matches_staged(journal, entry, path)


def _apply_created_directory_metadata(journal: MoveJournal) -> None:
    """Best-effort restore of source directory metadata on created directories."""
    directories = {
        entry.relative: entry for entry in journal.entries if entry.kind is EntryKind.DIRECTORY
    }
    for relative in sorted(
        journal.created_directories,
        key=lambda path: (-len(path.parts), path.as_posix()),
    ):
        entry = directories.get(relative)
        if entry is None:
            continue
        _apply_directory_metadata(journal.destination / relative, entry)


def _apply_directory_metadata(path: Path, entry: JournalEntry) -> None:
    """Apply recorded permission bits and time to a restored directory."""
    try:
        os.chmod(path, stat.S_IMODE(entry.mode))
        os.utime(path, ns=(entry.mtime_ns, entry.mtime_ns))
    except OSError:
        return


def _finalize(journal: MoveJournal) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """Remove emptied source directories."""
    return _prune_source(journal)


def _prune_source(journal: MoveJournal) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """Remove recorded source directories bottom-up and report the rest."""
    source = journal.source
    removed: list[Path] = []
    remaining: list[Path] = []
    directories = sorted(
        (entry.relative for entry in journal.entries if entry.kind is EntryKind.DIRECTORY),
        key=lambda path: (-len(path.parts), path.as_posix()),
    )
    for relative in directories:
        current = source / relative
        try:
            current.rmdir()
            removed.append(current)
        except OSError:
            remaining.append(current)
    return (
        tuple(sorted(removed, key=str)),
        tuple(sorted(remaining, key=str)),
    )


def _revert_entries(journal: MoveJournal) -> tuple[int, int, int, int]:
    """Restore every committed or staged entry, returning counts."""
    for entry in journal.entries:
        if entry.kind is not EntryKind.DIRECTORY:
            continue
        path = journal.source / entry.relative
        existed = path.is_dir()
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ExecutionError(f"Cannot recreate source directory {path}: {error}") from error
        if not existed:
            _apply_directory_metadata(path, entry)

    reverted = 0
    copied = 0
    symlinks = 0
    bytes_restored = 0
    for entry in reversed(journal.entries):
        if entry.kind is EntryKind.DIRECTORY:
            continue
        if entry.status is EntryStatus.PLANNED:
            continue
        if entry.status is EntryStatus.STAGED:
            _revert_staged(journal, entry)
        else:
            _revert_placed(journal, entry)
            if entry.device != journal.destination_device:
                copied += 1
            if entry.kind is EntryKind.SYMLINK:
                symlinks += 1
            else:
                bytes_restored += entry.size
            reverted += 1
        entry.status = EntryStatus.PLANNED
        write_journal(journal.destination, journal)
    return reverted, copied, symlinks, bytes_restored


def _revert_staged(journal: MoveJournal, entry: JournalEntry) -> None:
    """Delete one staged copy; the source was never touched."""
    if entry.stage is None:
        raise IntegrityError(f"Missing staging name for {entry.relative}")
    path = staging_path(journal.destination, entry.stage)
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        raise ExecutionError(f"Cannot remove staged copy {path}: {error}") from error


def _revert_placed(journal: MoveJournal, entry: JournalEntry) -> None:
    """Restore one placed entry to the source and remove the destination copy."""
    source_path = journal.source / entry.relative
    target = journal.destination / entry.relative
    source_exists = fsops.exists(source_path)
    target_exists = fsops.exists(target)

    if source_exists and target_exists:
        _verify_source(entry, source_path)
        if not _matches_placed(journal, entry, target):
            raise IntegrityError(f"Cannot revert {target}: destination does not match")
        _unlink(target)
        return
    if source_exists:
        _verify_source(entry, source_path)
        return
    if not target_exists:
        raise IntegrityError(
            f"Cannot revert {entry.relative}: both source and destination are missing"
        )
    if not _matches_placed(journal, entry, target):
        raise IntegrityError(f"Cannot revert {target}: destination does not match")
    try:
        source_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ExecutionError(f"Cannot create {source_path.parent}: {error}") from error

    if entry.device == journal.destination_device:
        fsops.move_replace(target, source_path)
        fsops.fsync_directory(source_path.parent)
        return

    if entry.kind is EntryKind.SYMLINK:
        _restore_symlink(entry, source_path)
    else:
        temp, _ = fsops.copy_verified_to(
            source_path.parent,
            target,
            expected_size=entry.size,
            verify=VerifyMode.HASH,
            name_hint=source_path.name,
        )
        try:
            fsops.apply_metadata(temp, mode=entry.mode, mtime_ns=entry.mtime_ns)
            _ = fsops.copy_extended_attributes(target, temp)
            fsops.move_replace(temp, source_path)
        finally:
            temp.unlink(missing_ok=True)
        fsops.fsync_directory(source_path.parent)
    _unlink(target)


def _restore_symlink(entry: JournalEntry, source_path: Path) -> None:
    """Recreate a cross-device symlink at its source path."""
    if entry.link_target is None:
        raise IntegrityError(f"Missing symlink target for {entry.relative}")
    temp = source_path.parent / f".{source_path.name}.{os.getpid()}.piclab-tmp"
    temp.unlink(missing_ok=True)
    try:
        try:
            os.symlink(entry.link_target, temp)
        except OSError as error:
            raise ExecutionError(f"Cannot restore symlink {source_path}: {error}") from error
        fsops.move_replace(temp, source_path)
    finally:
        temp.unlink(missing_ok=True)
    fsops.fsync_directory(source_path.parent)


def _remove_created_directories(journal: MoveJournal) -> int:
    """Remove empty destination directories created by the recorded run."""
    removed = 0
    for relative in sorted(
        journal.created_directories,
        key=lambda path: (-len(path.parts), path.as_posix()),
    ):
        path = journal.destination / relative
        if path.is_symlink():
            continue
        try:
            path.rmdir()
        except OSError:
            continue
        removed += 1
    return removed


def _unlink(path: Path) -> None:
    """Remove one file or symlink."""
    try:
        path.unlink()
    except OSError as error:
        raise ExecutionError(f"Cannot remove {path}: {error}") from error


def _validate_journal(journal: MoveJournal, source: Path, destination: Path) -> None:
    """Require the journal to belong to the requested roots."""
    if journal.source != source:
        raise JournalError(
            f"Journal belongs to source {journal.source}, not the requested {source}"
        )
    if journal.destination != destination:
        raise JournalError(
            f"Journal belongs to destination {journal.destination}, not the requested {destination}"
        )
    if journal.schema_version != 1:
        raise JournalError(f"Unsupported journal schema {journal.schema_version}")


def _require_directory(path: Path, label: str) -> None:
    """Require a root path to be an existing directory."""
    if not path.exists():
        raise ExecutionError(f"{label} does not exist: {path}")
    if not path.is_dir():
        raise ExecutionError(f"{label} is not a directory: {path}")


def _resolve(path: str | Path) -> Path:
    """Return an absolute, symlink-resolved path."""
    candidate = Path(path).expanduser()
    try:
        return candidate.resolve()
    except OSError:
        return candidate.absolute()
