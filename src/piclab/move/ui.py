"""Text and JSON rendering for the ``piclab move`` command."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Final

from piclab.cliui import BLUE, BOLD, RED, RESET, YELLOW

from .models import EntryKind, Issue, MovePlan, MoveResult

_COLUMN_CAP: Final[int] = 64
"""Maximum display width used for a path column before alignment degrades."""


def render_plan(plan: MovePlan, *, details: bool = False, color: bool = False) -> str:
    """Render a human-readable move plan.

    Args:
        plan: Plan to render.
        details: List every entry.
        color: Emit ANSI color codes.

    Returns:
        Text ending in a newline.
    """
    lines = [
        _paint("piclab move plan", BOLD, color),
        f"Source: {plan.source}",
        f"Destination: {plan.destination}",
        f"Mode: {'rename in place' if plan.same_device else 'cross-device copy-verify-delete'}",
        _entry_summary(plan),
        _bytes_line(plan),
        f"Free space: {_human_bytes(plan.free_bytes)}",
        f"Merged directories: {len(plan.merged_directories)}",
        f"New directories: {len(plan.new_directories)}",
    ]
    if plan.merged_directories:
        lines.append("")
        lines.append(_paint("[merges]", f"{BOLD}{BLUE}", color))
        lines.extend(f"    {relative.as_posix()}" for relative in plan.merged_directories)
    if details and plan.entries:
        lines.append("")
        lines.append(_paint("[entries]", f"{BOLD}{BLUE}", color))
        width = _column_width(
            relative.as_posix() for relative in (e.relative for e in plan.entries)
        )
        for entry in plan.entries:
            relative = entry.relative.as_posix()
            label = "directory" if entry.kind is EntryKind.DIRECTORY else entry.kind.value
            suffix = _paint(f"[{label}]", YELLOW, color)
            lines.append("    " + _padded(relative, suffix, width=width))
    if plan.issues:
        lines.append("")
        lines.append(_paint("[conflicts]", f"{BOLD}{RED}", color))
        lines.extend(_issue_lines(plan.issues, color=color))
        lines.append("")
        lines.append(f"Blocked: {len(plan.issues)} issue(s); nothing will be moved.")
    elif not plan.entries:
        lines.append("")
        lines.append("Source is empty; nothing to move.")
    return "\n".join(lines).rstrip() + "\n"


def render_plan_json(plan: MovePlan) -> str:
    """Render a plan as machine-readable JSON.

    Args:
        plan: Plan to render.

    Returns:
        Indented JSON ending in a newline.
    """
    payload: dict[str, object] = {
        "status": "planned" if plan.ready else "blocked",
        "source": str(plan.source),
        "destination": str(plan.destination),
        "same_device": plan.same_device,
        "source_device": plan.source_device,
        "destination_device": plan.destination_device,
        "verify": plan.options.verify.value,
        "reserve_bytes": plan.options.reserve_bytes,
        "summary": {
            "files": sum(1 for entry in plan.entries if entry.kind is EntryKind.FILE),
            "directories": sum(1 for entry in plan.entries if entry.kind is EntryKind.DIRECTORY),
            "symlinks": sum(1 for entry in plan.entries if entry.kind is EntryKind.SYMLINK),
            "bytes": plan.total_bytes,
            "cross_device_bytes": plan.cross_device_bytes,
            "free_bytes": plan.free_bytes,
            "merged_directories": len(plan.merged_directories),
            "new_directories": len(plan.new_directories),
            "issues": len(plan.issues),
        },
        "issues": [_issue_json(issue) for issue in plan.issues],
        "merged_directories": [path.as_posix() for path in plan.merged_directories],
        "new_directories": [path.as_posix() for path in plan.new_directories],
        "entries": [
            {
                "relative": entry.relative.as_posix(),
                "kind": entry.kind.value,
                "size": entry.size,
                "link_target": entry.link_target,
            }
            for entry in plan.entries
        ],
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def render_result(result: MoveResult, *, reverted: bool = False) -> str:
    """Render an applied or reverted result.

    Args:
        result: Counts returned by the executor.
        reverted: Render revert wording instead of apply wording.

    Returns:
        Text ending in a newline.
    """
    if reverted:
        lines = [
            (
                f"Reverted: {result.entries_reverted} entr"
                f"{'y' if result.entries_reverted == 1 else 'ies'} restored "
                f"({result.entries_copied} copied across devices)."
            ),
            f"Removed destination directories: {result.destination_directories_removed}",
        ]
    else:
        lines = [
            (
                f"Applied: {result.entries_moved} entr"
                f"{'y' if result.entries_moved == 1 else 'ies'} moved "
                f"({result.entries_copied} copied across devices, "
                f"{_human_bytes(result.bytes_moved)})."
            ),
            f"Directories created: {result.directories_created}",
            f"Removed source directories: {result.source_directories_removed}",
            f"Remaining source directories: {len(result.remaining_source_directories)}",
        ]
        if result.remaining_source_directories:
            lines.append("Directories with files left in place:")
            lines.extend(f"  {path}" for path in result.remaining_source_directories)
    if result.warnings:
        lines.append("Warnings:")
        lines.extend(f"  {warning}" for warning in result.warnings)
    return "\n".join(lines) + "\n"


def render_result_json(result: MoveResult, *, reverted: bool = False) -> str:
    """Render an applied or reverted result as JSON.

    Args:
        result: Counts returned by the executor.
        reverted: Mark the object as a revert.

    Returns:
        Indented JSON ending in a newline.
    """
    payload: dict[str, object] = {
        "status": "reverted" if reverted else "applied",
        "entries_moved": result.entries_moved,
        "entries_copied": result.entries_copied,
        "symlinks_moved": result.symlinks_moved,
        "directories_created": result.directories_created,
        "source_directories_removed": result.source_directories_removed,
        "remaining_source_directories": [str(path) for path in result.remaining_source_directories],
        "bytes_moved": result.bytes_moved,
        "warnings": list(result.warnings),
        "entries_reverted": result.entries_reverted,
        "destination_directories_removed": result.destination_directories_removed,
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _entry_summary(plan: MovePlan) -> str:
    """Return the entry-kind summary line."""
    files = sum(1 for entry in plan.entries if entry.kind is EntryKind.FILE)
    directories = sum(1 for entry in plan.entries if entry.kind is EntryKind.DIRECTORY)
    symlinks = sum(1 for entry in plan.entries if entry.kind is EntryKind.SYMLINK)
    return (
        f"Entries: {_plural(files, 'file')}, {_plural(directories, 'directory', 'directories')}, "
        f"{_plural(symlinks, 'symlink')}"
    )


def _bytes_line(plan: MovePlan) -> str:
    """Return the total and cross-device byte summary."""
    return (
        f"Size: {_human_bytes(plan.total_bytes)} total, "
        f"{_human_bytes(plan.cross_device_bytes)} cross-device"
    )


def _issue_lines(issues: tuple[Issue, ...], *, color: bool) -> list[str]:
    """Render blocking issues as aligned lines."""
    paths = [
        f"{issue.source}" + (f"  ->  {issue.destination}" if issue.destination else "")
        for issue in issues
    ]
    width = _column_width(paths)
    lines: list[str] = []
    for issue, path_text in zip(issues, paths, strict=True):
        label = _paint(f"[{issue.kind.value}]", RED, color)
        lines.append("    " + _padded(path_text, f"{label} {issue.detail}", width=width))
    return lines


def _issue_json(issue: Issue) -> dict[str, object]:
    """Serialize one issue."""
    return {
        "kind": issue.kind.value,
        "source": str(issue.source),
        "destination": None if issue.destination is None else str(issue.destination),
        "detail": issue.detail,
    }


def _human_bytes(count: int) -> str:
    """Return a compact binary byte size."""
    value = float(count)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{count} B"


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    """Return a count with its singular or plural noun."""
    noun = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {noun}"


def _column_width(texts: Iterable[str]) -> int:
    """Return the capped display width for a path column."""
    return min(max((len(text) for text in texts), default=0), _COLUMN_CAP)


def _padded(text: str, suffix: str, *, width: int) -> str:
    """Pad a path to a shared column, then append a suffix."""
    padding = " " * max(2, width + 2 - len(text))
    return f"{text}{padding}{suffix}"


def _paint(text: str, code: str, enabled: bool) -> str:
    """Wrap text in an ANSI code when color is enabled."""
    return f"{code}{text}{RESET}" if enabled else text
