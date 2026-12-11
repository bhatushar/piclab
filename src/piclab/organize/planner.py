"""Build a deterministic organize plan from discovered units and metadata.

The planner routes each asset unit to its library day folder and, for
Collection units, to an event ``exports/`` and ``masters/`` pair. Interactive
choices are supplied as data; when a required choice is missing the planner
raises ``InteractionRequiredError`` instead of guessing. The planner is
read-only and never creates directories, moves files, or renders output.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final

from .errors import (
    DestinationConflictError,
    InteractionRequiredError,
    MetadataNotFoundError,
    MissingFinalExportError,
)
from .models import AssetRole, AssetUnit, SourceFile, UnitMetadata, source_member_key
from .naming import NamingRequest, allocate_stems, assign_unit_filenames, sanitize_label
from .routing import (
    EXPORTS_DIRECTORY,
    MASTERS_DIRECTORY,
    existing_day_entries,
    master_files,
    plan_library_day_folder,
    resolve_event_directory,
    select_final_export,
    xmp_follows_export,
)

ORPHAN_REASON: Final[str] = "orphan sidecars"
TERMINATED_REASON: Final[str] = "left in place by decision"
NOT_SELECTED_REASON: Final[str] = "not selected for the library"


class ActionKind(StrEnum):
    """Whether a planned action moves or copies a source file."""

    MOVE = "move"
    COPY = "copy"


class RawDecision(StrEnum):
    """Resolution for a non-Collection unit that contains raw files."""

    MOVE = "move"
    TERMINATE = "terminate"


class DualExportDecision(StrEnum):
    """Resolution for a non-Collection unit with both edit and camera exports."""

    BOTH = "both"
    EDIT_ONLY = "edit"
    TERMINATE = "terminate"


@dataclass(frozen=True, slots=True)
class PlanDecisions:
    """Interactive choices collected before planning.

    Attributes:
        unit_labels: Resolved unit labels, including ``None`` for unlabeled.
        day_labels: Resolved library day labels keyed by calendar date.
        event_directories: Chosen collection event directories keyed by year
            and sanitized label.
        final_exports: Chosen collection final exports keyed by unit.
        raw_choices: Non-Collection raw decisions keyed by unit.
        dual_export_choices: Non-Collection edit/camera decisions keyed by unit.
    """

    unit_labels: Mapping[AssetUnit, str | None] = field(default_factory=dict[AssetUnit, str | None])
    day_labels: Mapping[date, str | None] = field(default_factory=dict[date, str | None])
    event_directories: Mapping[tuple[int, str | None], Path] = field(
        default_factory=dict[tuple[int, str | None], Path]
    )
    final_exports: Mapping[AssetUnit, SourceFile] = field(
        default_factory=dict[AssetUnit, SourceFile]
    )
    raw_choices: Mapping[AssetUnit, RawDecision] = field(
        default_factory=dict[AssetUnit, RawDecision]
    )
    dual_export_choices: Mapping[AssetUnit, DualExportDecision] = field(
        default_factory=dict[AssetUnit, DualExportDecision]
    )


@dataclass(frozen=True, slots=True)
class PlanAction:
    """One planned move or copy of a source file.

    Attributes:
        unit: Asset unit the source belongs to.
        source: Source file to move or copy.
        destination: Absolute destination path.
        kind: Move or copy.
    """

    unit: AssetUnit
    source: SourceFile
    destination: Path
    kind: ActionKind


@dataclass(frozen=True, slots=True)
class DirectoryRename:
    """An existing day folder that must be renamed before files are placed.

    Attributes:
        source: Existing folder to rename.
        destination: Free target name chosen for the date.
    """

    source: Path
    destination: Path


@dataclass(frozen=True, slots=True)
class PlannedUnit:
    """Routing outcome for one asset unit.

    Attributes:
        unit: Source asset unit.
        timestamp: Unit capture timestamp, or ``None`` for an orphan.
        label: Sanitized unit label, or ``None``.
        is_collection: Whether digiKam marks the unit as a collection.
        library_directory: Library day folder used by the unit, if any.
        event_directory: Collection event folder used by the unit, if any.
        actions: Planned move and copy actions.
        left_in_place: Source files intentionally not routed.
        orphan_sidecars: Sidecars that have no remaining media after routing.
        terminated: Whether the unit was left alone by an interactive choice.
    """

    unit: AssetUnit
    timestamp: datetime | None
    label: str | None
    is_collection: bool
    library_directory: Path | None
    event_directory: Path | None
    actions: tuple[PlanAction, ...]
    left_in_place: tuple[SourceFile, ...]
    orphan_sidecars: tuple[SourceFile, ...]
    terminated: bool = False


@dataclass(frozen=True, slots=True)
class OrganizePlan:
    """A complete, deterministic, read-only organize plan.

    Attributes:
        root: Resolved workspace root.
        units: Planned units in deterministic order.
        directory_renames: Day folder renames required before placement.
        unknown_files: Non-media files left untouched.
        keep_orphans: Whether orphan sidecars must be kept rather than deleted.
        left_in_place: Source files intentionally not routed.
        orphan_sidecars: Sidecars eligible for confirmed deletion.
    """

    root: Path
    units: tuple[PlannedUnit, ...]
    directory_renames: tuple[DirectoryRename, ...]
    unknown_files: tuple[Path, ...]
    keep_orphans: bool
    left_in_place: tuple[SourceFile, ...]
    orphan_sidecars: tuple[SourceFile, ...]

    @property
    def actions(self) -> tuple[PlanAction, ...]:
        """Return every planned action in deterministic unit order."""
        return tuple(action for planned in self.units for action in planned.actions)


@dataclass(frozen=True, slots=True)
class _Context:
    """Per-unit inputs shared by routing and planning."""

    unit: AssetUnit
    metadata: UnitMetadata | None
    timestamp: datetime | None
    is_collection: bool
    label: str | None


@dataclass(frozen=True, slots=True)
class _Routing:
    """Provisional routing for one unit before filenames are assigned."""

    specs: tuple[tuple[SourceFile, Path, ActionKind], ...]
    left_in_place: tuple[SourceFile, ...]
    orphan_sidecars: tuple[SourceFile, ...]
    terminated: bool


def build_plan(
    root: str | Path,
    units: Iterable[AssetUnit],
    metadata: Mapping[AssetUnit, UnitMetadata | None],
    decisions: PlanDecisions | None = None,
    *,
    keep_orphans: bool = False,
    unknown_files: Iterable[Path] = (),
) -> OrganizePlan:
    """Build the complete organize plan.

    Args:
        root: Workspace root.
        units: Discovered asset units.
        metadata: Resolved metadata per unit, with ``None`` for orphan units.
        decisions: Interactive choices. Missing required choices raise.
        keep_orphans: Keep orphan sidecars instead of marking them for deletion.
        unknown_files: Non-media files to report but leave untouched.

    Returns:
        The planned routing for every unit.

    Raises:
        MetadataNotFoundError: If a media unit has no resolved metadata.
        MissingFinalExportError: If a collection unit has no usable export.
        InteractionRequiredError: If a required interactive choice is missing.
    """
    workspace = Path(root).expanduser().resolve()
    choices = decisions or PlanDecisions()
    ordered = tuple(sorted(units, key=lambda unit: unit.sort_key))
    contexts = tuple(_context(unit, metadata, choices) for unit in ordered)
    routable = tuple(context for context in contexts if _needs_routing(context, choices))

    day_folders, renames = _resolve_day_folders(workspace, routable, choices)
    event_directories = _resolve_event_directories(workspace, routable, choices)
    provisional = {
        context.unit: _route(context, day_folders, event_directories, choices)
        for context in contexts
    }

    requests: list[NamingRequest] = []
    for context in contexts:
        routing = provisional[context.unit]
        if not routing.specs:
            continue
        directories = tuple(dict.fromkeys(directory for _, directory, _ in routing.specs))
        requests.append(
            NamingRequest(
                unit=context.unit,
                timestamp=_require_timestamp(context),
                destination_directories=directories,
            )
        )
    stems = allocate_stems(requests)

    planned_units = tuple(
        _finalize(context, provisional[context.unit], stems, day_folders, event_directories)
        for context in contexts
    )
    left_in_place = tuple(source for planned in planned_units for source in planned.left_in_place)
    orphan_sidecars = tuple(
        source for planned in planned_units for source in planned.orphan_sidecars
    )
    return OrganizePlan(
        root=workspace,
        units=planned_units,
        directory_renames=tuple(
            sorted(set(renames), key=lambda rename: (str(rename.source), str(rename.destination)))
        ),
        unknown_files=tuple(sorted(unknown_files, key=str)),
        keep_orphans=keep_orphans,
        left_in_place=left_in_place,
        orphan_sidecars=orphan_sidecars,
    )


def _context(
    unit: AssetUnit,
    metadata: Mapping[AssetUnit, UnitMetadata | None],
    decisions: PlanDecisions,
) -> _Context:
    """Prepare per-unit inputs and resolve labels for routable units."""
    resolved = metadata.get(unit)
    if resolved is None:
        if not unit.is_orphan:
            raise MetadataNotFoundError(f"Asset unit {unit.source_stem!r} has no resolved metadata")
        return _Context(
            unit=unit,
            metadata=None,
            timestamp=None,
            is_collection=False,
            label=_chosen_or_single_label(unit, None, decisions),
        )
    return _Context(
        unit=unit,
        metadata=resolved,
        timestamp=resolved.timestamp,
        is_collection=resolved.is_collection,
        label=_chosen_or_single_label(unit, resolved, decisions),
    )


def _chosen_or_single_label(
    unit: AssetUnit,
    metadata: UnitMetadata | None,
    decisions: PlanDecisions,
) -> str | None:
    """Return a decision or unambiguous label without prompting."""
    if unit in decisions.unit_labels:
        return sanitize_label(decisions.unit_labels[unit])
    if metadata is None or len(metadata.label_candidates) != 1:
        return None
    return sanitize_label(metadata.label_candidates[0])


def _resolve_unit_label(
    context: _Context,
    decisions: PlanDecisions,
) -> str | None:
    """Resolve a routable unit label, prompting instead of guessing."""
    if context.unit in decisions.unit_labels:
        return sanitize_label(decisions.unit_labels[context.unit])
    if context.metadata is None:
        return None
    candidates = context.metadata.label_candidates
    if len(candidates) > 1:
        names = ", ".join(candidates)
        raise InteractionRequiredError(
            f"Multiple labels for asset unit {context.unit.source_stem!r}: {names}"
        )
    return sanitize_label(candidates[0]) if candidates else None


def _needs_routing(context: _Context, decisions: PlanDecisions) -> bool:
    """Return whether a unit will place files and therefore needs a day label."""
    if context.metadata is None:
        return False
    if context.is_collection:
        return True
    unit = context.unit
    if unit.files_with_role(AssetRole.RAW):
        choice = decisions.raw_choices.get(unit)
        if choice is None:
            raise InteractionRequiredError(
                f"Non-collection asset unit {unit.source_stem!r} contains raw files"
            )
        return choice is RawDecision.MOVE
    if unit.files_with_role(AssetRole.EDIT_EXPORT) and unit.files_with_role(AssetRole.CAM_EXPORT):
        choice = decisions.dual_export_choices.get(unit)
        if choice is None:
            raise InteractionRequiredError(
                f"Non-collection asset unit {unit.source_stem!r} has both edit and camera exports"
            )
        return choice is not DualExportDecision.TERMINATE
    return True


def _resolve_day_folders(
    root: Path,
    contexts: tuple[_Context, ...],
    decisions: PlanDecisions,
) -> tuple[dict[date, Path], tuple[DirectoryRename, ...]]:
    """Resolve one library day folder per date and collect renames."""
    labels_by_day: dict[date, set[str | None]] = defaultdict(set)
    for context in contexts:
        if context.timestamp is None:
            continue
        labels_by_day[context.timestamp.date()].add(_resolve_unit_label(context, decisions))

    folders: dict[date, Path] = {}
    renames: list[DirectoryRename] = []
    for current in sorted(labels_by_day, key=lambda day: day.isoformat()):
        label = _day_label(root, current, labels_by_day[current], decisions)
        resolved = plan_library_day_folder(root, current, label)
        folders[current] = resolved.directory
        if resolved.rename_from is not None:
            renames.append(
                DirectoryRename(source=resolved.rename_from, destination=resolved.directory)
            )
    return folders, tuple(renames)


def _day_label(
    root: Path,
    day: date,
    incoming: set[str | None],
    decisions: PlanDecisions,
) -> str | None:
    """Choose the single day label for a date."""
    if day in decisions.day_labels:
        return sanitize_label(decisions.day_labels[day])
    existing = existing_day_entries(root, day)
    if len(existing) > 1:
        names = ", ".join(entry.name for entry in existing)
        raise DestinationConflictError(
            f"Multiple library folders already exist for {day.isoformat()}: {names}"
        )
    if len(existing) == 1:
        existing_label = _label_from_day_name(day, existing[0].name)
        distinct = sorted(incoming, key=lambda value: ((value or "").casefold(), value or ""))
        if len(distinct) == 1 and distinct[0] == existing_label:
            return existing_label
        raise InteractionRequiredError(
            f"Existing library folder label differs for {day.isoformat()}: {existing_label!r}"
        )
    distinct = sorted(incoming, key=lambda value: ((value or "").casefold(), value or ""))
    if len(distinct) > 1:
        names = ", ".join(repr(value) if value is not None else "unlabeled" for value in distinct)
        raise InteractionRequiredError(f"Incoming labels disagree for {day.isoformat()}: {names}")
    return distinct[0] if distinct else None


def _label_from_day_name(day: date, name: str) -> str | None:
    """Return the label embedded in an existing day folder name."""
    prefix = f"{day.day:02d}"
    if name == prefix:
        return None
    return name[len(prefix) + 1 :]


def _resolve_event_directories(
    root: Path,
    contexts: tuple[_Context, ...],
    decisions: PlanDecisions,
) -> dict[tuple[int, str | None], Path]:
    """Resolve collection event directories for every label and year."""
    dates: dict[tuple[int, str | None], list[date]] = defaultdict(list)
    for context in contexts:
        if not context.is_collection or context.timestamp is None:
            continue
        year = context.timestamp.year
        key = (year, _resolve_unit_label(context, decisions))
        dates[key].append(context.timestamp.date())

    resolved: dict[tuple[int, str | None], Path] = {}
    for key, values in sorted(dates.items(), key=lambda item: (item[0][0], item[0][1] or "")):
        year, label = key
        resolved[key] = resolve_event_directory(
            root,
            year,
            label,
            min(values),
            chosen=decisions.event_directories.get(key),
        )
    return resolved


def _route(
    context: _Context,
    day_folders: Mapping[date, Path],
    event_directories: Mapping[tuple[int, str | None], Path],
    decisions: PlanDecisions,
) -> _Routing:
    """Route one unit to its provisional destinations."""
    if context.metadata is None:
        files = context.unit.files
        return _Routing(
            specs=(),
            left_in_place=files,
            orphan_sidecars=files,
            terminated=False,
        )
    if context.is_collection:
        return _route_collection(context, day_folders, event_directories, decisions)
    return _route_non_collection(context, day_folders, decisions)


def _route_collection(
    context: _Context,
    day_folders: Mapping[date, Path],
    event_directories: Mapping[tuple[int, str | None], Path],
    decisions: PlanDecisions,
) -> _Routing:
    """Route a Collection unit to library copies, exports, and masters."""
    timestamp = _require_timestamp(context)
    library = day_folders[timestamp.date()]
    event = event_directories[(timestamp.year, _resolve_unit_label(context, decisions))]
    exports = event / EXPORTS_DIRECTORY
    masters = event / MASTERS_DIRECTORY

    final_export = select_final_export(
        context.unit,
        decisions.final_exports.get(context.unit),
    )
    specs: list[tuple[SourceFile, Path, ActionKind]] = [
        (final_export, library, ActionKind.COPY),
        (final_export, exports, ActionKind.MOVE),
    ]
    master_members = master_files(context.unit, final_export)
    for source in master_members:
        specs.append((source, masters, ActionKind.MOVE))
    for xmp in context.unit.files_with_role(AssetRole.XMP):
        if xmp is final_export or xmp in master_members:
            continue
        if xmp_follows_export(context.unit, xmp, final_export):
            specs.append((xmp, library, ActionKind.COPY))
            specs.append((xmp, exports, ActionKind.MOVE))

    covered = {source for source, _, _ in specs}
    left = tuple(source for source in context.unit.files if source not in covered)
    return _Routing(
        specs=tuple(specs),
        left_in_place=left,
        orphan_sidecars=_orphaned_sidecars(context.unit, covered),
        terminated=False,
    )


def _route_non_collection(
    context: _Context,
    day_folders: Mapping[date, Path],
    decisions: PlanDecisions,
) -> _Routing:
    """Route a non-Collection unit to the library day folder."""
    unit = context.unit
    moving = _non_collection_members(unit, decisions)
    if moving is None:
        return _Routing(
            specs=(),
            left_in_place=unit.files,
            orphan_sidecars=(),
            terminated=True,
        )
    timestamp = _require_timestamp(context)
    library = day_folders[timestamp.date()]

    moved_media = {source for source in moving if not source.is_sidecar}
    moving_extensions = {source.extension for source in moved_media}
    remaining_media = tuple(
        source for source in unit.files if not source.is_sidecar and source not in moved_media
    )

    moved = set(moving)
    for xmp in unit.files_with_role(AssetRole.XMP):
        if _xmp_moves(xmp, moving_extensions, remaining_media):
            moved.add(xmp)

    specs = tuple((source, library, ActionKind.MOVE) for source in unit.files if source in moved)
    left = tuple(source for source in unit.files if source not in moved)
    return _Routing(
        specs=specs,
        left_in_place=left,
        orphan_sidecars=_orphaned_sidecars(unit, moved),
        terminated=False,
    )


def _non_collection_members(
    unit: AssetUnit,
    decisions: PlanDecisions,
) -> tuple[SourceFile, ...] | None:
    """Return the media members a non-Collection unit will move.

    ``None`` means the unit was terminated by an interactive choice.
    """
    raws = unit.files_with_role(AssetRole.RAW)
    if raws:
        choice = decisions.raw_choices.get(unit)
        if choice is None:
            raise InteractionRequiredError(
                f"Non-collection asset unit {unit.source_stem!r} contains raw files"
            )
        return None if choice is RawDecision.TERMINATE else raws

    edits = unit.files_with_role(AssetRole.EDIT_EXPORT)
    camera = unit.files_with_role(AssetRole.CAM_EXPORT)
    if edits and camera:
        choice = decisions.dual_export_choices.get(unit)
        if choice is None:
            raise InteractionRequiredError(
                f"Non-collection asset unit {unit.source_stem!r} has both edit and camera exports"
            )
        if choice is DualExportDecision.TERMINATE:
            return None
        return edits + camera if choice is DualExportDecision.BOTH else edits

    for role in (AssetRole.EDIT_EXPORT, AssetRole.CAM_EXPORT, AssetRole.STANDARD_MEDIA):
        candidates = unit.files_with_role(role)
        if candidates:
            return (candidates[0],)
    members = tuple(source for source in unit.files if not source.is_sidecar)
    if not members:
        raise MissingFinalExportError(
            f"Asset unit {unit.source_stem!r} has no library display file"
        )
    return (members[0],)


def _xmp_moves(
    xmp: SourceFile,
    moving_extensions: set[str],
    remaining_media: tuple[SourceFile, ...],
) -> bool:
    """Return whether a non-Collection XMP follows the moved media."""
    if xmp.paired_extension is not None:
        paired = xmp.paired_extension.casefold()
        if paired in {extension.casefold() for extension in moving_extensions}:
            return True
        matches_remaining = any(source.extension.casefold() == paired for source in remaining_media)
        return not matches_remaining and not remaining_media
    return not remaining_media


def _orphaned_sidecars(
    unit: AssetUnit,
    moved: set[SourceFile],
) -> tuple[SourceFile, ...]:
    """Return sidecars that lose their media after routing."""
    moved_media = [source for source in unit.files if not source.is_sidecar and source in moved]
    remaining_media = [
        source for source in unit.files if not source.is_sidecar and source not in moved
    ]
    orphaned: list[SourceFile] = []
    for source in unit.files:
        if source in moved or source.role not in (AssetRole.XMP, AssetRole.GCD):
            continue
        if source.paired_extension is None:
            if not remaining_media:
                orphaned.append(source)
            continue
        paired = source.paired_extension.casefold()
        matches_moved = any(item.extension.casefold() == paired for item in moved_media)
        matches_remaining = any(item.extension.casefold() == paired for item in remaining_media)
        if not matches_remaining and (matches_moved or not remaining_media):
            orphaned.append(source)
    return tuple(orphaned)


def _finalize(
    context: _Context,
    routing: _Routing,
    stems: Mapping[AssetUnit, str],
    day_folders: Mapping[date, Path],
    event_directories: Mapping[tuple[int, str | None], Path],
) -> PlannedUnit:
    """Assign canonical filenames and build the planned unit."""
    timestamp = context.timestamp
    day = timestamp.date() if timestamp is not None else None
    library = day_folders.get(day) if day is not None and routing.specs else None
    event = (
        event_directories.get((timestamp.year, context.label))
        if timestamp is not None and context.is_collection and routing.specs
        else None
    )
    if not routing.specs:
        return PlannedUnit(
            unit=context.unit,
            timestamp=timestamp,
            label=context.label,
            is_collection=context.is_collection,
            library_directory=library,
            event_directory=event,
            actions=(),
            left_in_place=routing.left_in_place,
            orphan_sidecars=routing.orphan_sidecars,
            terminated=routing.terminated,
        )

    destinations: dict[SourceFile, list[Path]] = defaultdict(list)
    for source, directory, _ in routing.specs:
        destinations[source].append(directory)
    names = assign_unit_filenames(
        stems[context.unit],
        context.unit,
        {source: tuple(paths) for source, paths in destinations.items()},
    )
    actions = tuple(
        sorted(
            (
                PlanAction(
                    unit=context.unit,
                    source=source,
                    destination=directory / names[source],
                    kind=kind,
                )
                for source, directory, kind in routing.specs
            ),
            key=lambda action: (
                source_member_key(action.source),
                str(action.destination),
                action.kind.value,
            ),
        )
    )
    return PlannedUnit(
        unit=context.unit,
        timestamp=timestamp,
        label=context.label,
        is_collection=context.is_collection,
        library_directory=library,
        event_directory=event,
        actions=actions,
        left_in_place=routing.left_in_place,
        orphan_sidecars=routing.orphan_sidecars,
        terminated=routing.terminated,
    )


def _require_timestamp(context: _Context) -> datetime:
    """Return the unit timestamp or raise when metadata is missing."""
    if context.timestamp is None:
        raise MetadataNotFoundError(
            f"Asset unit {context.unit.source_stem!r} has no metadata timestamp"
        )
    return context.timestamp
