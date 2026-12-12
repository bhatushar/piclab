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
from collections.abc import Mapping
from enum import StrEnum
from typing import Final, TextIO

from .executor import ExecutionResult
from .planner import ActionKind, OrganizePlan, PlanAction, PlannedUnit

RESET: Final[str] = "\x1b[0m"
BOLD: Final[str] = "\x1b[1m"
RED: Final[str] = "\x1b[31m"
GREEN: Final[str] = "\x1b[32m"
YELLOW: Final[str] = "\x1b[33m"
BLUE: Final[str] = "\x1b[34m"
CYAN: Final[str] = "\x1b[36m"

DEFAULT_PAGER: Final[str] = "less -FRX"
"""Pager used when ``PAGER`` is unset or empty."""


class ColorMode(StrEnum):
    """When ANSI color should be used."""

    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"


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
    command = shlex.split(environment.get("PAGER", "").strip() or DEFAULT_PAGER)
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
        details: Include every action, unknown file, and left-in-place path.
        color: Emit ANSI color codes.

    Returns:
        Text ending in a newline.
    """
    summary = _summary(plan)
    lines = [
        _paint("piclab organize plan", BOLD, color),
        f"Root: {plan.root}",
        (
            f"Units: {summary['units']} "
            f"({summary['collections']} collection, "
            f"{summary['library_units']} library, "
            f"{summary['orphan_units']} orphan)"
        ),
        (f"Actions: {summary['actions']} ({summary['copies']} copy, {summary['moves']} move)"),
        (
            f"Left in place: {summary['left_in_place']}; "
            f"orphan sidecars: {summary['orphan_sidecars']}; "
            f"unknown files: {summary['unknown_files']}"
        ),
        f"Directory renames: {summary['directory_renames']}",
        "",
    ]

    for planned in plan.units:
        lines.extend(_unit_lines(planned, details=details, color=color))

    if details:
        lines.extend(_detail_lines(plan, color=color))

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
    """Return plan counts used by text and JSON rendering."""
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


def _unit_lines(planned: PlannedUnit, *, details: bool, color: bool) -> list[str]:
    """Render one planned unit."""
    kind = "collection" if planned.is_collection else "library"
    if planned.unit.is_orphan:
        kind = "orphan"
    timestamp = "-" if planned.timestamp is None else planned.timestamp.isoformat(sep=" ")
    label = planned.label or "(unlabeled)"
    heading = (
        f"  {timestamp}  {_paint(label, CYAN, color)}  "
        f"{_paint(f'[{kind}]', YELLOW if planned.is_collection else BLUE, color)}"
    )
    lines = [heading]
    if planned.library_directory is not None:
        lines.append(f"    library: {planned.library_directory}")
    if planned.event_directory is not None:
        lines.append(f"    event:   {planned.event_directory}")
    if planned.terminated:
        lines.append(f"    {_paint('terminated by decision', RED, color)}")
    copies = sum(1 for action in planned.actions if action.kind is ActionKind.COPY)
    moves = len(planned.actions) - copies
    lines.append(f"    actions: {len(planned.actions)} ({copies} copy, {moves} move)")
    if planned.left_in_place:
        lines.append(f"    left in place: {len(planned.left_in_place)}")
    if planned.orphan_sidecars:
        lines.append(f"    orphan sidecars: {len(planned.orphan_sidecars)}")
    if details:
        lines.extend(_action_lines(planned.actions, color=color))
    return lines


def _action_lines(actions: tuple[PlanAction, ...], *, color: bool) -> list[str]:
    """Render every action in one unit."""
    lines: list[str] = []
    for action in actions:
        code = GREEN if action.kind is ActionKind.COPY else BLUE
        kind = _paint(action.kind.value, code, color)
        lines.append(f"      {kind}  {action.source.path} -> {action.destination}")
    return lines


def _detail_lines(plan: OrganizePlan, *, color: bool) -> list[str]:
    """Render global details that are hidden from the summary."""
    lines: list[str] = []
    if plan.directory_renames:
        lines.append("")
        lines.append(_paint("Directory renames", BOLD, color))
        lines.extend(
            f"  {rename.source} -> {rename.destination}" for rename in plan.directory_renames
        )
    if plan.unknown_files:
        lines.append("")
        lines.append(_paint("Unknown files left untouched", BOLD, color))
        lines.extend(f"  {path}" for path in plan.unknown_files)
    if plan.left_in_place:
        lines.append("")
        lines.append(_paint("Left in place", BOLD, color))
        lines.extend(f"  {source.path}" for source in plan.left_in_place)
    if plan.orphan_sidecars:
        lines.append("")
        title = (
            "Orphan sidecars kept" if plan.keep_orphans else "Orphan sidecars eligible for deletion"
        )
        lines.append(_paint(title, BOLD, color))
        lines.extend(f"  {source.path}" for source in plan.orphan_sidecars)
    return lines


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
