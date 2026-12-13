"""Read-only preflight planning for ``piclab move``.

Planning never creates, renames, or deletes anything. It walks the source
without following symlinks, compares every entry with the destination, and
collects all blocking issues so a user can fix them in one pass.
"""

from __future__ import annotations

import os
import shutil
import stat
from collections import defaultdict
from pathlib import Path

from . import fsops
from .journal import JOURNAL_DIRECTORY as MOVE_STATE_DIRECTORY
from .journal import journal_exists
from .models import (
    Entry,
    EntryKind,
    Issue,
    IssueKind,
    MoveOptions,
    MovePlan,
    collision_key,
)

ORGANIZE_STATE_DIRECTORY = ".piclab-organize"
"""Tool state directory owned by ``piclab organize``."""


def plan_move(
    source: str | Path,
    destination: str | Path,
    *,
    options: MoveOptions | None = None,
) -> MovePlan:
    """Build a read-only plan for moving the contents of ``source`` into ``destination``.

    Args:
        source: Source root whose contents are moved.
        destination: Existing destination root that receives the contents.
        options: Verification and free-space options.

    Returns:
        A plan that is either ready or carries every blocking issue found.
    """
    effective = MoveOptions() if options is None else options
    src = _resolve_root(source)
    dst = _resolve_root(destination)
    issues: list[Issue] = []

    if not _is_directory(src):
        issues.append(
            Issue(IssueKind.MISSING_PATH, src, None, "Source is not an existing directory")
        )
        return _empty_plan(src, dst, effective, issues)
    if not _is_directory(dst):
        issues.append(
            Issue(
                IssueKind.MISSING_PATH,
                dst,
                None,
                "Destination is not an existing directory",
            )
        )
        return _empty_plan(src, dst, effective, issues)
    _check_roots(src, dst, issues)
    _check_tool_state(src, dst, issues)
    if issues:
        return _empty_plan(src, dst, effective, issues)

    try:
        source_device = fsops.device_of(src)
        destination_device = fsops.device_of(dst)
        free_bytes = shutil.disk_usage(dst).free
    except OSError as error:
        issues.append(Issue(IssueKind.UNREADABLE, dst, None, f"Cannot inspect roots: {error}"))
        return _empty_plan(src, dst, effective, issues)

    entries = _scan_source(src, issues)
    entries.sort(key=lambda entry: entry.relative.as_posix())
    _check_name_collisions(entries, src, dst, issues)
    _check_hardlinks(entries, src, dst, issues)

    merged: list[Path] = []
    created: list[Path] = []
    for entry in entries:
        _check_destination_entry(
            entry,
            src,
            dst,
            issues,
            merged=merged,
            created=created,
        )

    _check_destination_devices(dst, merged, destination_device, issues)

    files = [entry for entry in entries if entry.kind is not EntryKind.DIRECTORY]
    total_bytes = sum(entry.size for entry in files if entry.kind is EntryKind.FILE)
    cross_device_bytes = sum(
        entry.size
        for entry in files
        if entry.kind is EntryKind.FILE and entry.device != destination_device
    )
    if cross_device_bytes + effective.reserve_bytes > free_bytes:
        issues.append(
            Issue(
                IssueKind.INSUFFICIENT_SPACE,
                src,
                dst,
                (
                    f"Need {cross_device_bytes + effective.reserve_bytes} bytes of free "
                    f"space on the destination but only {free_bytes} are available"
                ),
            )
        )

    issues.sort(key=lambda issue: (issue.kind.value, str(issue.source), str(issue.destination)))
    return MovePlan(
        source=src,
        destination=dst,
        entries=tuple(entries),
        issues=tuple(issues),
        source_device=source_device,
        destination_device=destination_device,
        free_bytes=free_bytes,
        total_bytes=total_bytes,
        cross_device_bytes=cross_device_bytes,
        merged_directories=tuple(sorted(merged, key=str)),
        new_directories=tuple(sorted(created, key=_directory_order)),
        options=effective,
    )


def _resolve_root(path: str | Path) -> Path:
    """Return an absolute, symlink-resolved root path."""
    candidate = Path(path).expanduser()
    try:
        return candidate.resolve()
    except OSError:
        return candidate.absolute()


def _is_directory(path: Path) -> bool:
    """Return whether a path is a directory, following root symlinks."""
    try:
        return path.is_dir()
    except OSError:
        return False


def _empty_plan(
    source: Path,
    destination: Path,
    options: MoveOptions,
    issues: list[Issue],
) -> MovePlan:
    """Return a plan with no entries and the collected issues."""
    return MovePlan(
        source=source,
        destination=destination,
        entries=(),
        issues=tuple(issues),
        source_device=0,
        destination_device=0,
        free_bytes=0,
        total_bytes=0,
        cross_device_bytes=0,
        merged_directories=(),
        new_directories=(),
        options=options,
    )


def _check_roots(source: Path, destination: Path, issues: list[Issue]) -> None:
    """Reject identical, nested, or filesystem-root paths."""
    if source.parent == source or destination.parent == destination:
        issues.append(
            Issue(
                IssueKind.MISSING_PATH,
                source if source.parent == source else destination,
                None,
                "Refusing to use a filesystem root as a move path",
            )
        )
        return
    if source == destination:
        issues.append(
            Issue(IssueKind.OVERLAP, source, destination, "Source and destination are the same")
        )
    elif destination.is_relative_to(source):
        issues.append(
            Issue(
                IssueKind.OVERLAP,
                source,
                destination,
                "Destination is inside the source",
            )
        )
    elif source.is_relative_to(destination):
        issues.append(
            Issue(
                IssueKind.OVERLAP,
                source,
                destination,
                "Source is inside the destination",
            )
        )


def _check_tool_state(source: Path, destination: Path, issues: list[Issue]) -> None:
    """Refuse to move other piclab state directories or start over live state."""
    for root, label in ((source, "source"), (destination, "destination")):
        state = root / MOVE_STATE_DIRECTORY
        if fsops.exists(state):
            if journal_exists(root):
                detail = (
                    f"The {label} contains move state at {state}; "
                    "finish it with --resume or --revert"
                )
            else:
                detail = (
                    f"The {label} contains incomplete move state at {state}; "
                    "remove it before retrying"
                )
            issues.append(
                Issue(
                    IssueKind.ACTIVE_JOURNAL,
                    state,
                    destination if root is source else state,
                    detail,
                )
            )
        organize = root / ORGANIZE_STATE_DIRECTORY
        if fsops.exists(organize):
            issues.append(
                Issue(
                    IssueKind.ACTIVE_JOURNAL,
                    organize,
                    destination if root is source else organize,
                    (
                        f"The {label} contains organizer state at {organize}; "
                        "finish or remove it before moving"
                    ),
                )
            )


def _scan_source(source: Path, issues: list[Issue]) -> list[Entry]:
    """Walk the source without following symlinks and collect every entry."""
    entries: list[Entry] = []

    def visit(directory: Path) -> None:
        try:
            with os.scandir(directory) as iterator:
                children = sorted(iterator, key=lambda child: child.name)
        except OSError as error:
            issues.append(
                Issue(IssueKind.UNREADABLE, directory, None, f"Cannot list directory: {error}")
            )
            return
        for child in children:
            path = Path(child.path)
            relative = path.relative_to(source)
            try:
                details = child.stat(follow_symlinks=False)
            except OSError as error:
                issues.append(
                    Issue(IssueKind.UNREADABLE, path, None, f"Cannot stat entry: {error}")
                )
                continue
            if child.is_symlink():
                try:
                    target = os.readlink(path)
                except OSError as error:
                    issues.append(
                        Issue(
                            IssueKind.UNREADABLE,
                            path,
                            None,
                            f"Cannot read symlink target: {error}",
                        )
                    )
                    continue
                entries.append(_entry(relative, EntryKind.SYMLINK, details, target))
            elif stat.S_ISDIR(details.st_mode):
                entries.append(_entry(relative, EntryKind.DIRECTORY, details))
                visit(path)
            elif stat.S_ISREG(details.st_mode):
                entries.append(_entry(relative, EntryKind.FILE, details))
            else:
                issues.append(
                    Issue(
                        IssueKind.UNSUPPORTED_ENTRY,
                        path,
                        None,
                        "Only files, directories, and symlinks can be moved",
                    )
                )

    visit(source)
    return entries


def _entry(
    relative: Path,
    kind: EntryKind,
    details: os.stat_result,
    link_target: str | None = None,
) -> Entry:
    """Build one entry from an ``lstat`` result."""
    return Entry(
        relative=relative,
        kind=kind,
        size=0 if kind is EntryKind.DIRECTORY else details.st_size,
        mtime_ns=details.st_mtime_ns,
        mode=details.st_mode,
        device=details.st_dev,
        inode=details.st_ino,
        link_target=link_target,
        nlink=details.st_nlink,
    )


def _check_name_collisions(
    entries: list[Entry],
    source: Path,
    destination: Path,
    issues: list[Issue],
) -> None:
    """Detect source names that collapse to one destination name."""
    groups: dict[str, list[Path]] = defaultdict(list)
    for entry in entries:
        groups[collision_key(entry.relative)].append(entry.relative)
    for relatives in groups.values():
        if len(relatives) < 2:
            continue
        names = ", ".join(relative.as_posix() for relative in sorted(relatives, key=str))
        issues.append(
            Issue(
                IssueKind.NAME_COLLISION,
                source / relatives[0],
                destination / relatives[0],
                f"Names collide after case folding or Unicode normalization: {names}",
            )
        )


def _check_hardlinks(
    entries: list[Entry],
    source: Path,
    destination: Path,
    issues: list[Issue],
) -> None:
    """Reject hard-link sets, which a copy would silently split."""
    groups: dict[tuple[int, int], list[Path]] = defaultdict(list)
    for entry in entries:
        if entry.kind is EntryKind.FILE and entry.nlink > 1:
            groups[(entry.device, entry.inode)].append(entry.relative)
    for relatives in groups.values():
        if len(relatives) < 2:
            continue
        names = ", ".join(relative.as_posix() for relative in sorted(relatives, key=str))
        issues.append(
            Issue(
                IssueKind.HARDLINK_SET,
                source / relatives[0],
                destination / relatives[0],
                f"Hard-linked files cannot be moved without splitting the links: {names}",
            )
        )


def _check_destination_entry(
    entry: Entry,
    source: Path,
    destination: Path,
    issues: list[Issue],
    *,
    merged: list[Path],
    created: list[Path],
) -> None:
    """Compare one source entry with its destination path."""
    target = destination / entry.relative
    try:
        target_kind = _kind_of(target)
    except OSError as error:
        issues.append(
            Issue(IssueKind.UNREADABLE, target, None, f"Cannot stat destination entry: {error}")
        )
        return

    if entry.kind is EntryKind.DIRECTORY:
        if target_kind is EntryKind.DIRECTORY:
            merged.append(entry.relative)
        elif target_kind is None:
            created.append(entry.relative)
        else:
            issues.append(
                Issue(
                    IssueKind.DIRECTORY_CONFLICT,
                    source / entry.relative,
                    target,
                    f"Source directory collides with a destination {target_kind.value}",
                )
            )
        return

    if target_kind is None:
        return
    if target_kind is EntryKind.DIRECTORY:
        reason = f"Source {entry.kind.value} collides with a destination directory"
        kind = IssueKind.DIRECTORY_CONFLICT
    else:
        reason = f"Destination {target_kind.value} already exists"
        kind = IssueKind.FILE_CONFLICT
    issues.append(Issue(kind, source / entry.relative, target, reason))


def _check_destination_devices(
    destination: Path,
    merged: list[Path],
    destination_device: int,
    issues: list[Issue],
) -> None:
    """Reject destination directories that live on another filesystem."""
    checked: dict[Path, int] = {}
    for path in [destination, *(destination / relative for relative in merged)]:
        if path in checked:
            continue
        try:
            device = fsops.device_of(path)
        except OSError as error:
            issues.append(
                Issue(IssueKind.UNREADABLE, path, None, f"Cannot inspect destination: {error}")
            )
            continue
        checked[path] = device
        if device != destination_device:
            issues.append(
                Issue(
                    IssueKind.MULTIPLE_FILESYSTEMS,
                    path,
                    path,
                    "Destination directories span multiple filesystems",
                )
            )


def _kind_of(path: Path) -> EntryKind | None:
    """Return the kind of an existing path, or ``None`` when absent."""
    try:
        details = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(details.st_mode):
        return EntryKind.SYMLINK
    if stat.S_ISDIR(details.st_mode):
        return EntryKind.DIRECTORY
    if stat.S_ISREG(details.st_mode):
        return EntryKind.FILE
    return EntryKind.FILE


def _directory_order(relative: Path) -> tuple[int, str]:
    """Sort directories parents-first, then by path."""
    return (len(relative.parts), relative.as_posix())
