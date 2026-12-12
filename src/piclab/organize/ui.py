"""Color, pager, and report rendering for the organizer.

The renderer is intentionally plain: it turns a plan or execution result into
deterministic text or JSON. Colors are opt-in based on the selected mode, the
stream's terminal status, and ``NO_COLOR``. Paging is only used for an
interactive terminal and is disabled for JSON.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final, TextIO

from .executor import ExecutionResult
from .planner import (
    ActionKind,
    DirectoryRename,
    OrganizePlan,
    PlanAction,
    PlannedUnit,
)
from .routing import (
    COLLECTION_DIRECTORY,
    EXPORTS_DIRECTORY,
    LIBRARY_DIRECTORY,
    MASTERS_DIRECTORY,
)

RESET: Final[str] = "\x1b[0m"
BOLD: Final[str] = "\x1b[1m"
RED: Final[str] = "\x1b[31m"
GREEN: Final[str] = "\x1b[32m"
YELLOW: Final[str] = "\x1b[33m"
BLUE: Final[str] = "\x1b[34m"

DEFAULT_PAGER: Final[str] = "less -FRX"
"""Pager used when ``PAGER`` is unset or empty."""

COLUMN_CAP: Final[int] = 64
"""Maximum display width used for a text column before alignment degrades."""


class ColorMode(StrEnum):
    """When ANSI color should be used."""

    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"


@dataclass(frozen=True, slots=True)
class _TextCounts:
    """Counts used by the human-readable plan summary."""

    collection_units: int
    library_units: int
    files_to_place: int
    extension_counts: tuple[tuple[str, int], ...]
    left_in_place: int
    orphan_sidecars: int
    unknown_files: int
    directory_renames: int

    @property
    def routed_units(self) -> int:
        """Return the number of routed units with at least one action."""
        return self.collection_units + self.library_units


@dataclass(frozen=True, slots=True)
class _UnitActions:
    """One planned unit and the actions routed to a destination group."""

    unit: PlannedUnit
    actions: tuple[PlanAction, ...]


@dataclass(frozen=True, slots=True)
class _LibraryGroup:
    """Library day folder and the units that place files in it."""

    directory: Path
    units: tuple[_UnitActions, ...]


@dataclass(frozen=True, slots=True)
class _CollectionGroup:
    """Collection event folder and its destination file counts."""

    directory: Path
    units: tuple[_UnitActions, ...]
    master_files: int
    export_files: int


class _LeftoverStatus(StrEnum):
    """Outcome of a file that is not routed into the plan."""

    LEFT_IN_PLACE = "left-in-place"
    ORPHAN_DELETE = "orphan-delete"
    ORPHAN_KEEP = "orphan-keep"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class _LeftoverLine:
    """One leftover file shown in the ``[leftovers]`` section."""

    path: Path
    status: _LeftoverStatus


@dataclass(frozen=True, slots=True)
class _PlanView:
    """Grouped text-plan data derived from one plan."""

    counts: _TextCounts
    renames: tuple[DirectoryRename, ...]
    library: tuple[_LibraryGroup, ...]
    collection: tuple[_CollectionGroup, ...]
    leftovers: tuple[_LeftoverLine, ...]


_LEFTOVER_LABELS: Final[dict[_LeftoverStatus, str]] = {
    _LeftoverStatus.LEFT_IN_PLACE: "Left in place",
    _LeftoverStatus.ORPHAN_DELETE: "Orphan: to be deleted",
    _LeftoverStatus.ORPHAN_KEEP: "Orphan: left in place",
    _LeftoverStatus.UNKNOWN: "Unknown: left in place",
}

_LEFTOVER_ORDER: Final[dict[_LeftoverStatus, int]] = {
    _LeftoverStatus.LEFT_IN_PLACE: 0,
    _LeftoverStatus.ORPHAN_DELETE: 1,
    _LeftoverStatus.ORPHAN_KEEP: 1,
    _LeftoverStatus.UNKNOWN: 2,
}


def resolve_color(
    mode: ColorMode,
    stream: TextIO,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return whether ANSI color should be written to ``stream``.

    ``always`` wins over terminal detection and ``NO_COLOR``. ``never`` always
    disables color. ``auto`` enables color only for a terminal without a
    ``NO_COLOR`` entry in the environment.

    Args:
        mode: Requested color mode.
        stream: Output stream that will receive the text.
        env: Environment mapping. Defaults to ``os.environ``.

    Returns:
        ``True`` when ANSI color should be emitted.
    """
    if mode is ColorMode.ALWAYS:
        return True
    if mode is ColorMode.NEVER:
        return False
    environment = os.environ if env is None else env
    if "NO_COLOR" in environment:
        return False
    return stream.isatty()


def _pager_command(command: list[str]) -> list[str]:
    """Enable mouse scrolling when the pager is ``less``.

    The extra option is passed only to the pager process. Neither ``os.environ``
    nor the caller's environment mapping is modified.
    """
    if not command or Path(command[0]).stem.casefold() != "less":
        return command
    if any(option in {"--mouse", "--no-mouse"} for option in command[1:]):
        return command
    return [*command, "--mouse"]


def write_output(
    text: str,
    *,
    stream: TextIO | None = None,
    no_pager: bool = False,
    env: Mapping[str, str] | None = None,
) -> None:
    """Write rendered text directly or through ``PAGER``.

    Paging is skipped when ``no_pager`` is set, when the stream is not a
    terminal, or when the pager cannot be started.

    Args:
        text: Complete rendered text, normally ending in a newline.
        stream: Destination stream. Defaults to ``sys.stdout``.
        no_pager: Disable paging even on a terminal.
        env: Environment mapping. Defaults to ``os.environ``.
    """
    target = sys.stdout if stream is None else stream
    if no_pager or not target.isatty():
        _write_direct(target, text)
        return

    environment = os.environ if env is None else env
    command = _pager_command(shlex.split(environment.get("PAGER", "").strip() or DEFAULT_PAGER))
    if not command:
        _write_direct(target, text)
        return
    try:
        completed = subprocess.run(
            command,
            input=text,
            text=True,
            stdout=target,
            check=False,
        )
    except OSError:
        _write_direct(target, text)
        return
    if completed.returncode != 0:
        _write_direct(target, text)


def render_plan(plan: OrganizePlan, *, details: bool = False, color: bool = False) -> str:
    """Render a human-readable plan.

    Args:
        plan: Plan to render.
        details: Include every planned action in the destination sections.
        color: Emit ANSI color codes.

    Returns:
        Text ending in a newline.
    """
    view = _build_view(plan)
    lines = _summary_lines(
        plan.root,
        view.counts,
        keep_orphans=plan.keep_orphans,
        color=color,
    )
    sections = (
        _rename_lines(view.renames, root=plan.root, color=color),
        _library_lines(view.library, root=plan.root, details=details, color=color),
        _collection_lines(view.collection, root=plan.root, details=details, color=color),
        _leftover_lines(view.leftovers, color=color),
    )
    for section in sections:
        if not section:
            continue
        lines.append("")
        lines.extend(section)
    return "\n".join(lines).rstrip() + "\n"


def render_plan_json(plan: OrganizePlan) -> str:
    """Render a plan as machine-readable JSON.

    Args:
        plan: Plan to render.

    Returns:
        Indented JSON ending in a newline.
    """
    payload: dict[str, object] = {
        "status": "planned",
        "root": str(plan.root),
        "keep_orphans": plan.keep_orphans,
        "summary": _summary(plan),
        "units": [_unit_json(planned) for planned in plan.units],
        "directory_renames": [
            {
                "source": str(rename.source),
                "destination": str(rename.destination),
            }
            for rename in plan.directory_renames
        ],
        "unknown_files": [str(path) for path in plan.unknown_files],
        "left_in_place": [str(source.path) for source in plan.left_in_place],
        "orphan_sidecars": [str(source.path) for source in plan.orphan_sidecars],
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def render_result(result: ExecutionResult) -> str:
    """Render an applied execution result.

    Args:
        result: Counts and cleanup information returned by the executor.

    Returns:
        Text ending in a newline.
    """
    lines = [
        (
            f"Applied: {result.moved} moved, {result.copied} copied, "
            f"{result.deleted_orphans} orphan sidecar(s) deleted."
        ),
        f"Removed source directories: {len(result.removed_directories)}",
        f"Remaining source directories: {len(result.remaining_directories)}",
    ]
    if result.remaining_directories:
        lines.append("Directories with files left in place:")
        lines.extend(f"  {path}" for path in result.remaining_directories)
    return "\n".join(lines) + "\n"


def render_result_json(result: ExecutionResult) -> str:
    """Render an applied execution result as JSON.

    Args:
        result: Counts and cleanup information returned by the executor.

    Returns:
        Indented JSON ending in a newline.
    """
    payload: dict[str, object] = {
        "status": "applied",
        "copied": result.copied,
        "moved": result.moved,
        "deleted_orphans": result.deleted_orphans,
        "removed_directories": [str(path) for path in result.removed_directories],
        "remaining_directories": [str(path) for path in result.remaining_directories],
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def render_error_json(message: str, exit_code: int, *, status: str = "error") -> str:
    """Render a machine-readable failure object.

    Args:
        message: Human-readable failure description.
        exit_code: Process exit status the CLI will return.
        status: Short machine-readable status such as ``error`` or ``conflict``.

    Returns:
        Indented JSON ending in a newline.
    """
    payload: dict[str, object] = {
        "status": status,
        "exit_code": exit_code,
        "error": message,
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _write_direct(stream: TextIO, text: str) -> None:
    """Write and flush text without paging."""
    _ = stream.write(text)
    stream.flush()


def _paint(text: str, code: str, enabled: bool) -> str:
    """Wrap text in an ANSI code when color is enabled."""
    return f"{code}{text}{RESET}" if enabled else text


def _summary(plan: OrganizePlan) -> dict[str, int]:
    """Return plan counts used by JSON rendering."""
    actions = plan.actions
    copies = sum(1 for action in actions if action.kind is ActionKind.COPY)
    collections = sum(1 for planned in plan.units if planned.is_collection)
    orphans = sum(1 for planned in plan.units if planned.unit.is_orphan)
    return {
        "units": len(plan.units),
        "collections": collections,
        "library_units": len(plan.units) - collections - orphans,
        "orphan_units": orphans,
        "actions": len(actions),
        "copies": copies,
        "moves": len(actions) - copies,
        "left_in_place": len(plan.left_in_place),
        "orphan_sidecars": len(plan.orphan_sidecars),
        "unknown_files": len(plan.unknown_files),
        "directory_renames": len(plan.directory_renames),
    }


def _build_view(plan: OrganizePlan) -> _PlanView:
    """Collect the grouped data used by text rendering."""
    return _PlanView(
        counts=_text_counts(plan),
        renames=plan.directory_renames,
        library=_library_groups(plan),
        collection=_collection_groups(plan),
        leftovers=_leftover_entries(plan),
    )


def _text_counts(plan: OrganizePlan) -> _TextCounts:
    """Return summary counts for the text plan."""
    routed = tuple(planned for planned in plan.units if planned.actions)
    collections = sum(1 for planned in routed if planned.is_collection)
    placed: dict[Path, str] = {}
    for planned in plan.units:
        for action in planned.actions:
            if action.source.path not in placed:
                placed[action.source.path] = action.source.extension
    orphan_paths = {source.path for source in plan.orphan_sidecars}
    left_paths = {source.path for source in plan.left_in_place} - orphan_paths
    return _TextCounts(
        collection_units=collections,
        library_units=len(routed) - collections,
        files_to_place=len(placed),
        extension_counts=_extension_counts(placed.values()),
        left_in_place=len(left_paths),
        orphan_sidecars=len(plan.orphan_sidecars),
        unknown_files=len(plan.unknown_files),
        directory_renames=len(plan.directory_renames),
    )


def _extension_counts(extensions: Iterable[str]) -> tuple[tuple[str, int], ...]:
    """Return literal extension counts sorted by count then label."""
    counts: Counter[str] = Counter()
    for extension in extensions:
        label = extension.removeprefix(".").upper() or "?"
        counts[label] += 1
    return tuple(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _library_groups(plan: OrganizePlan) -> tuple[_LibraryGroup, ...]:
    """Group library actions by day folder."""
    groups: dict[Path, list[_UnitActions]] = {}
    for planned in plan.units:
        directory = planned.library_directory
        if directory is None:
            continue
        actions = tuple(
            action for action in planned.actions if action.destination.parent == directory
        )
        if not actions:
            continue
        groups.setdefault(directory, []).append(_UnitActions(planned, actions))
    return tuple(
        _LibraryGroup(directory=directory, units=tuple(groups[directory]))
        for directory in sorted(groups, key=str)
    )


def _collection_groups(plan: OrganizePlan) -> tuple[_CollectionGroup, ...]:
    """Group collection actions by event folder and destination kind."""
    groups: dict[Path, list[_UnitActions]] = {}
    master_counts: dict[Path, int] = {}
    export_counts: dict[Path, int] = {}
    for planned in plan.units:
        directory = planned.event_directory
        if directory is None:
            continue
        masters = directory / MASTERS_DIRECTORY
        exports = directory / EXPORTS_DIRECTORY
        actions = tuple(
            action for action in planned.actions if action.destination.parent in (masters, exports)
        )
        if not actions:
            continue
        groups.setdefault(directory, []).append(_UnitActions(planned, actions))
        for action in actions:
            if action.destination.parent == masters:
                master_counts[directory] = master_counts.get(directory, 0) + 1
            elif action.destination.parent == exports:
                export_counts[directory] = export_counts.get(directory, 0) + 1
    return tuple(
        _CollectionGroup(
            directory=directory,
            units=tuple(groups[directory]),
            master_files=master_counts.get(directory, 0),
            export_files=export_counts.get(directory, 0),
        )
        for directory in sorted(groups, key=str)
    )


def _leftover_entries(plan: OrganizePlan) -> tuple[_LeftoverLine, ...]:
    """Return non-routed files in display order."""
    orphan_paths = {source.path for source in plan.orphan_sidecars}
    entries: list[_LeftoverLine] = []
    seen: set[Path] = set()
    for source in plan.left_in_place:
        if source.path in orphan_paths or source.path in seen:
            continue
        seen.add(source.path)
        entries.append(
            _LeftoverLine(
                path=_relative_path(source.path, plan.root),
                status=_LeftoverStatus.LEFT_IN_PLACE,
            )
        )
    orphan_status = (
        _LeftoverStatus.ORPHAN_KEEP if plan.keep_orphans else _LeftoverStatus.ORPHAN_DELETE
    )
    for source in plan.orphan_sidecars:
        if source.path in seen:
            continue
        seen.add(source.path)
        entries.append(
            _LeftoverLine(
                path=_relative_path(source.path, plan.root),
                status=orphan_status,
            )
        )
    for path in plan.unknown_files:
        if path in seen:
            continue
        seen.add(path)
        entries.append(
            _LeftoverLine(
                path=_relative_path(path, plan.root),
                status=_LeftoverStatus.UNKNOWN,
            )
        )
    entries.sort(
        key=lambda entry: (
            _LEFTOVER_ORDER[entry.status],
            entry.path.as_posix().casefold(),
            entry.path.as_posix(),
        )
    )
    return tuple(entries)


def _summary_lines(
    root: Path,
    counts: _TextCounts,
    *,
    keep_orphans: bool,
    color: bool,
) -> list[str]:
    """Render the text plan summary."""
    lines = [
        _paint("piclab organize plan", BOLD, color),
        f"Root: {root}",
        (
            f"Units: {counts.routed_units} "
            f"({counts.collection_units} collection, {counts.library_units} library)"
        ),
    ]
    if counts.files_to_place:
        extensions = ", ".join(f"{count} {label}" for label, count in counts.extension_counts)
        lines.append(f"Files to place: {counts.files_to_place} ({extensions})")
    else:
        lines.append("Files to place: 0")
    lines.append(f"Left in place by decision: {counts.left_in_place}")
    orphan_state = "left in place" if keep_orphans else "to be deleted"
    lines.append(f"Orphan sidecars ({orphan_state}): {counts.orphan_sidecars}")
    lines.append(f"Unknown files: {counts.unknown_files}")
    if counts.directory_renames:
        lines.append(f"Library folder renames: {counts.directory_renames}")
    return lines


def _rename_lines(
    renames: tuple[DirectoryRename, ...],
    *,
    root: Path,
    color: bool,
) -> list[str]:
    """Render planned library folder renames."""
    if not renames:
        return []
    base = root / LIBRARY_DIRECTORY
    sources = [_relative_path(rename.source, base).as_posix() for rename in renames]
    width = _column_width(sources)
    lines = [_section_header("library folder renames", BLUE, color)]
    for rename, source_text in zip(renames, sources, strict=True):
        destination_text = _relative_path(rename.destination, base).as_posix()
        suffix = f"-> {_paint(destination_text, BLUE, color)}"
        lines.append(
            _padded_path(
                source_text,
                suffix,
                width=width,
                color_code=BLUE,
                enabled=color,
            )
        )
    return lines


def _library_lines(
    groups: tuple[_LibraryGroup, ...],
    *,
    root: Path,
    details: bool,
    color: bool,
) -> list[str]:
    """Render library day folders and optional per-file actions."""
    if not groups:
        return []
    base = root / LIBRARY_DIRECTORY
    path_texts = [_relative_path(group.directory, base).as_posix() for group in groups]
    width = _column_width(path_texts)
    action_width = _unit_action_width(groups, root=root) if details else 0
    lines = [_section_header("library", BLUE, color)]
    for index, (group, path_text) in enumerate(zip(groups, path_texts, strict=True)):
        if details and index:
            lines.append("")
        files = sum(len(unit_actions.actions) for unit_actions in group.units)
        stats = f"[{_plural(len(group.units), 'unit')}, {_plural(files, 'file')}]"
        lines.append(
            _padded_path(
                path_text,
                stats,
                width=width,
                color_code=BLUE,
                enabled=color,
            )
        )
        if details:
            _append_unit_blocks(
                lines,
                group.units,
                root=root,
                event_directory=None,
                width=action_width,
                color=color,
                separate_units=False,
            )
    return lines


def _collection_lines(
    groups: tuple[_CollectionGroup, ...],
    *,
    root: Path,
    details: bool,
    color: bool,
) -> list[str]:
    """Render collection event folders and optional per-file actions."""
    if not groups:
        return []
    base = root / COLLECTION_DIRECTORY
    path_texts = [_relative_path(group.directory, base).as_posix() for group in groups]
    width = _column_width(path_texts)
    action_width = _unit_action_width(groups, root=root) if details else 0
    lines = [_section_header("collection", YELLOW, color)]
    for index, (group, path_text) in enumerate(zip(groups, path_texts, strict=True)):
        if details and index:
            lines.append("")
        parts = [_plural(len(group.units), "unit")]
        if group.master_files:
            parts.append(_plural(group.master_files, "master"))
        if group.export_files:
            parts.append(_plural(group.export_files, "export"))
        stats = f"[{', '.join(parts)}]"
        lines.append(
            _padded_path(
                path_text,
                stats,
                width=width,
                color_code=YELLOW,
                enabled=color,
            )
        )
        if details:
            _append_unit_blocks(
                lines,
                group.units,
                root=root,
                event_directory=group.directory,
                width=action_width,
                color=color,
            )
    return lines


def _leftover_lines(
    entries: tuple[_LeftoverLine, ...],
    *,
    color: bool,
) -> list[str]:
    """Render the per-file leftovers section."""
    if not entries:
        return []
    path_texts = [entry.path.as_posix() for entry in entries]
    width = _column_width(path_texts)
    lines = ["[leftovers]"]
    for entry, path_text in zip(entries, path_texts, strict=True):
        status_color = RED if entry.status is _LeftoverStatus.ORPHAN_DELETE else YELLOW
        status = _paint(f"[{_LEFTOVER_LABELS[entry.status]}]", status_color, color)
        lines.append("    " + _padded_path(path_text, status, width=width))
    return lines


def _append_unit_blocks(
    lines: list[str],
    units: tuple[_UnitActions, ...],
    *,
    root: Path,
    event_directory: Path | None,
    width: int,
    color: bool,
    separate_units: bool = True,
) -> None:
    """Append detail blocks for a group, optionally separating source units."""
    for index, unit_actions in enumerate(units):
        if separate_units and index:
            lines.append("")
        lines.extend(
            _render_unit_actions(
                unit_actions,
                root=root,
                event_directory=event_directory,
                width=width,
                color=color,
            )
        )


def _render_unit_actions(
    unit_actions: _UnitActions,
    *,
    root: Path,
    event_directory: Path | None,
    width: int,
    color: bool,
) -> list[str]:
    """Render one source unit's destination actions."""
    source_color = BLUE if event_directory is None else YELLOW
    lines: list[str] = []
    for action in unit_actions.actions:
        source_text = _relative_path(action.source.path, root).as_posix()
        if event_directory is None:
            destination_text = action.destination.name
            destination_color = BLUE
        else:
            destination_text = _relative_path(
                action.destination,
                event_directory,
            ).as_posix()
            destination_color = (
                GREEN if destination_text.startswith(f"{EXPORTS_DIRECTORY}/") else BLUE
            )
        suffix = f"-> {_paint(destination_text, destination_color, color)}"
        lines.append(
            "    "
            + _padded_path(
                source_text,
                suffix,
                width=width,
                color_code=source_color,
                enabled=color,
            )
        )
    return lines


def _unit_action_width(
    groups: Iterable[_LibraryGroup | _CollectionGroup],
    *,
    root: Path,
) -> int:
    """Return the aligned source column across a destination section."""
    return _column_width(
        _relative_path(action.source.path, root).as_posix()
        for group in groups
        for unit_actions in group.units
        for action in unit_actions.actions
    )


def _section_header(title: str, code: str, enabled: bool) -> str:
    """Render a bold, colored section header."""
    return _paint(f"[{title}]", f"{BOLD}{code}", enabled)


def _column_width(texts: Iterable[str], *, cap: int = COLUMN_CAP) -> int:
    """Return the capped display width for one column."""
    return min(max((_display_width(text) for text in texts), default=0), cap)


def _padded_path(
    path_text: str,
    suffix: str,
    *,
    width: int,
    color_code: str | None = None,
    enabled: bool = False,
) -> str:
    """Pad a path to the shared column, then paint it."""
    padding = " " * max(2, width + 2 - _display_width(path_text))
    painted = path_text if color_code is None else _paint(path_text, color_code, enabled)
    return f"{painted}{padding}{suffix}"


def _display_width(text: str) -> int:
    """Return the terminal display width of plain text."""
    width = 0
    for character in text:
        if unicodedata.combining(character):
            continue
        width += 2 if unicodedata.east_asian_width(character) in {"W", "F"} else 1
    return width


def _relative_path(path: Path, base: Path) -> Path:
    """Return ``path`` relative to ``base`` when possible."""
    try:
        return path.relative_to(base)
    except ValueError:
        return path


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    """Return a count and its singular or plural noun."""
    noun = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {noun}"


def _unit_json(planned: PlannedUnit) -> dict[str, object]:
    """Serialize one planned unit."""
    return {
        "source_directory": str(planned.unit.parent),
        "source_stem": planned.unit.source_stem,
        "timestamp": None if planned.timestamp is None else planned.timestamp.isoformat(),
        "label": planned.label,
        "is_collection": planned.is_collection,
        "library_directory": (
            None if planned.library_directory is None else str(planned.library_directory)
        ),
        "event_directory": (
            None if planned.event_directory is None else str(planned.event_directory)
        ),
        "terminated": planned.terminated,
        "actions": [_action_json(action) for action in planned.actions],
        "left_in_place": [str(source.path) for source in planned.left_in_place],
        "orphan_sidecars": [str(source.path) for source in planned.orphan_sidecars],
    }


def _action_json(action: PlanAction) -> dict[str, str]:
    """Serialize one action."""
    return {
        "source": str(action.source.path),
        "destination": str(action.destination),
        "kind": action.kind.value,
    }
