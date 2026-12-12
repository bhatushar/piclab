"""Destination directories and derivative selection for the organizer.

This module is pure routing: it names library day folders, resolves collection
event folders, chooses the final export of a collection unit, and computes the
master set. It never mutates the filesystem and never renders or prompts.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final

from .errors import (
    DestinationConflictError,
    InteractionRequiredError,
    MissingFinalExportError,
)
from .models import AssetRole, AssetUnit, SourceFile, source_member_key

LIBRARY_DIRECTORY: Final[str] = "library"
"""Directory created directly below the workspace root for display assets."""

COLLECTION_DIRECTORY: Final[str] = "collection"
"""Directory created directly below the workspace root for collection assets."""

MASTERS_DIRECTORY: Final[str] = "masters"
"""Event subdirectory that holds raw files, sidecars, and non-final media."""

EXPORTS_DIRECTORY: Final[str] = "exports"
"""Event subdirectory that holds the final export."""

MONTH_NAMES: Final[tuple[str, ...]] = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
"""Hardcoded English month names used in library paths."""

EVENT_DATE_SEPARATOR: Final[str] = "-"
EVENT_LABEL_SEPARATOR: Final[str] = "_"


@dataclass(frozen=True, slots=True)
class DayFolder:
    """The resolved library day folder for one calendar date.

    Attributes:
        directory: Folder that will receive every library copy for the date.
        rename_from: Existing single-day folder to rename first, if any.
    """

    directory: Path
    rename_from: Path | None


def month_folder_name(day: date) -> str:
    """Return the ``MM_MonthName`` library component for a date.

    Args:
        day: Calendar date.

    Returns:
        A folder name such as ``12_December``.
    """
    return f"{day.month:02d}_{MONTH_NAMES[day.month - 1]}"


def library_month_directory(root: str | Path, day: date) -> Path:
    """Return the ``library/<YYYY>/<MM>_<MonthName>`` directory for a date.

    Args:
        root: Workspace root.
        day: Calendar date.

    Returns:
        The month directory below ``root``.
    """
    return Path(root) / LIBRARY_DIRECTORY / f"{day.year:04d}" / month_folder_name(day)


def library_day_name(day: date, label: str | None) -> str:
    """Return the ``DD`` or ``DD_<label>`` library day component.

    Args:
        day: Calendar date.
        label: Sanitized label, or ``None`` for an unlabeled day.

    Returns:
        The day folder name.
    """
    base = f"{day.day:02d}"
    return base if label is None else f"{base}{EVENT_LABEL_SEPARATOR}{label}"


def library_day_directory(root: str | Path, day: date, label: str | None) -> Path:
    """Return a library day folder path for a date and optional label.

    Args:
        root: Workspace root.
        day: Calendar date.
        label: Sanitized label, or ``None`` for an unlabeled day.

    Returns:
        The day folder path below ``root``.
    """
    return library_month_directory(root, day) / library_day_name(day, label)


def existing_day_entries(root: str | Path, day: date) -> tuple[Path, ...]:
    """Return existing entries that name the same library day.

    A matching entry is the bare two-digit day or any name that starts with the
    two-digit day and an underscore.

    Args:
        root: Workspace root.
        day: Calendar date.

    Returns:
        Matching entries in deterministic name order.
    """
    month = library_month_directory(root, day)
    if not month.is_dir():
        return ()
    prefix = f"{day.day:02d}"
    try:
        entries = sorted(month.iterdir(), key=lambda path: path.name)
    except OSError:
        return ()
    return tuple(
        entry for entry in entries if entry.name == prefix or entry.name.startswith(f"{prefix}_")
    )


def competing_day_labels(
    incoming: Iterable[str | None],
    existing_label: str | None = None,
) -> tuple[str, ...]:
    """Return the distinct labels that compete for one library day.

    Unlabeled incoming units and an unlabeled existing day folder do not compete
    with a real label. Results are sorted case-insensitively.

    Args:
        incoming: Sanitized labels from units routed to the day.
        existing_label: Label of the single existing day folder, if any.

    Returns:
        Distinct non-empty labels in deterministic order.
    """
    labels = {label for label in incoming if label is not None}
    if existing_label is not None:
        labels.add(existing_label)
    return tuple(sorted(labels, key=lambda label: (label.casefold(), label)))


def plan_library_day_folder(root: str | Path, day: date, label: str | None) -> DayFolder:
    """Resolve the library day folder without creating or renaming anything.

    A single existing day folder is reused, or renamed to the requested label
    when that target name is free. Multiple existing folders for one date are
    rejected. A file that occupies the target is rejected.

    Args:
        root: Workspace root.
        day: Calendar date.
        label: Sanitized label chosen for the date, or ``None``.

    Returns:
        The resolved day folder and an optional rename source.

    Raises:
        DestinationConflictError: If several day folders exist for the date or
            the target is occupied by a non-directory or a different folder.
    """
    existing = existing_day_entries(root, day)
    if len(existing) > 1:
        names = ", ".join(entry.name for entry in existing)
        raise DestinationConflictError(
            f"Multiple library folders already exist for {day.isoformat()}: {names}"
        )
    if existing and not existing[0].is_dir():
        raise DestinationConflictError(f"Library day target is not a directory: {existing[0]}")

    target = library_day_directory(root, day, label)
    if target.exists():
        if not target.is_dir():
            raise DestinationConflictError(f"Library day target is not a directory: {target}")
        if not existing or not target.samefile(existing[0]):
            raise DestinationConflictError(
                f"Library day target is already occupied by another folder: {target}"
            )
        return DayFolder(directory=target, rename_from=None)

    rename_from = existing[0] if existing else None
    return DayFolder(directory=target, rename_from=rename_from)


def collection_year_directory(root: str | Path, year: int) -> Path:
    """Return the ``collection/<YYYY>`` directory for a year.

    Args:
        root: Workspace root.
        year: Four-digit year.

    Returns:
        The year directory below ``root``.
    """
    return Path(root) / COLLECTION_DIRECTORY / f"{year:04d}"


def existing_event_directories(
    root: str | Path,
    year: int,
    label: str,
) -> tuple[Path, ...]:
    """Return existing event folders for one year and label.

    Matching names start with ``<YYYY>-`` and end with ``_<label>``, compared
    case-insensitively.

    Args:
        root: Workspace root.
        year: Four-digit year.
        label: Sanitized event label.

    Returns:
        Matching directories in deterministic name order.
    """
    year_directory = collection_year_directory(root, year)
    if not year_directory.is_dir():
        return ()
    prefix = f"{year:04d}{EVENT_DATE_SEPARATOR}"
    suffix = f"{EVENT_LABEL_SEPARATOR}{label}".casefold()
    try:
        entries = sorted(year_directory.iterdir(), key=lambda path: path.name)
    except OSError:
        return ()
    return tuple(
        entry
        for entry in entries
        if entry.is_dir()
        and entry.name.startswith(prefix)
        and entry.name.casefold().endswith(suffix)
    )


def event_folder_name(year: int, earliest: date, label: str | None) -> str:
    """Return the event folder name for a year and label.

    Args:
        year: Four-digit year.
        earliest: Earliest date for the label in the batch and year.
        label: Sanitized label, or ``None`` for the misc folder.

    Returns:
        ``<YYYY>-<MM>-<DD>_<label>`` or ``<YYYY>_Misc``.
    """
    year_text = f"{year:04d}"
    if label is None:
        return f"{year_text}_Misc"
    date_text = (
        f"{earliest.year:04d}{EVENT_DATE_SEPARATOR}"
        f"{earliest.month:02d}{EVENT_DATE_SEPARATOR}"
        f"{earliest.day:02d}"
    )
    return f"{date_text}{EVENT_LABEL_SEPARATOR}{label}"


def resolve_event_directory(
    root: str | Path,
    year: int,
    label: str | None,
    earliest: date,
    *,
    chosen: Path | None = None,
) -> Path:
    """Resolve the collection event directory for a unit.

    An existing single match is reused. Ambiguity requires ``chosen`` to select
    one of the matches. A missing match uses the canonical creation name.

    Args:
        root: Workspace root.
        year: Four-digit year.
        label: Sanitized label, or ``None`` for the misc folder.
        earliest: Earliest date for the label in the batch and year.
        chosen: Event directory selected interactively when several match.

    Returns:
        The event directory path.

    Raises:
        DestinationConflictError: If the chosen directory is invalid or the
            target name is occupied by a file.
        InteractionRequiredError: If several event directories match and no
            choice was supplied.
    """
    if label is not None:
        matches = existing_event_directories(root, year, label)
        if len(matches) > 1:
            if chosen is None:
                names = ", ".join(path.name for path in matches)
                raise InteractionRequiredError(
                    f"Multiple event folders match {year} label {label!r}: {names}"
                )
            if chosen not in matches:
                raise DestinationConflictError(
                    f"Chosen event folder is not an existing match: {chosen}"
                )
            return chosen
        if chosen is not None:
            if len(matches) != 1 or chosen != matches[0]:
                raise DestinationConflictError(
                    f"Chosen event folder is not an existing match: {chosen}"
                )
            return chosen
        if len(matches) == 1:
            return matches[0]

    target = collection_year_directory(root, year) / event_folder_name(year, earliest, label)
    if target.exists() and not target.is_dir():
        raise DestinationConflictError(f"Collection event target is not a directory: {target}")
    return target


def final_export_candidates(unit: AssetUnit) -> tuple[SourceFile, ...]:
    """Return the files eligible to be a collection final export.

    Edit exports win. Camera exports are considered only when no edit exists.
    A standalone media file is eligible only when the unit has no raw, greycard,
    or camera peer.

    Args:
        unit: Asset unit to inspect.

    Returns:
        Eligible members in deterministic order, possibly empty.
    """
    edits = unit.files_with_role(AssetRole.EDIT_EXPORT)
    if edits:
        return edits
    camera = unit.files_with_role(AssetRole.CAM_EXPORT)
    if camera:
        return camera
    if unit.is_orphan:
        return ()
    peers = unit.files_with_role(AssetRole.RAW) + unit.files_with_role(AssetRole.GCD)
    if peers or unit.files_with_role(AssetRole.EDIT_EXPORT):
        return ()
    return unit.files_with_role(AssetRole.STANDARD_MEDIA)


def select_final_export(
    unit: AssetUnit,
    chosen: SourceFile | None = None,
) -> SourceFile:
    """Select the final export for a collection unit.

    Args:
        unit: Collection asset unit.
        chosen: Interactively chosen candidate when several are eligible.

    Returns:
        The selected member.

    Raises:
        MissingFinalExportError: If no candidate exists or ``chosen`` is not an
            eligible candidate.
        InteractionRequiredError: If several candidates exist and no choice was
            supplied.
    """
    candidates = final_export_candidates(unit)
    if not candidates:
        raise MissingFinalExportError(f"Collection unit {unit.source_stem!r} has no final export")
    if chosen is not None:
        if chosen not in candidates:
            raise MissingFinalExportError(
                f"{chosen.name} is not a final export candidate for {unit.source_stem!r}"
            )
        return chosen
    if len(candidates) > 1:
        names = ", ".join(source.name for source in candidates)
        raise InteractionRequiredError(
            f"Multiple final exports for collection unit {unit.source_stem!r}: {names}"
        )
    return next(iter(candidates))


def xmp_follows_export(unit: AssetUnit, xmp: SourceFile, final_export: SourceFile) -> bool:
    """Return whether an XMP sidecar belongs with the final export.

    Generic XMP follows the final export. A paired XMP follows the final export
    when its paired extension matches it, or when no member has that extension.

    Args:
        unit: Asset unit containing the sidecar.
        xmp: XMP sidecar.
        final_export: Selected final export.

    Returns:
        ``True`` when the sidecar should be copied to the library and moved to
        the exports folder.
    """
    if xmp.paired_extension is None:
        return True
    paired = xmp.paired_extension.casefold()
    matches = [
        source
        for source in unit.files
        if not source.is_sidecar and source.extension.casefold() == paired
    ]
    if not matches:
        return True
    return any(source is final_export for source in matches)


def master_files(unit: AssetUnit, final_export: SourceFile) -> tuple[SourceFile, ...]:
    """Return the collection master set for a unit.

    Raw files, GCD sidecars, non-final media, and XMP sidecars that do not
    follow the final export are masters.

    Args:
        unit: Collection asset unit.
        final_export: Selected final export.

    Returns:
        Masters in deterministic member order.
    """
    masters: list[SourceFile] = []
    for source in unit.files:
        if source is final_export:
            continue
        if source.role is AssetRole.XMP and xmp_follows_export(unit, source, final_export):
            continue
        masters.append(source)
    return tuple(sorted(masters, key=source_member_key))


def sidecar_matches_any_extension(
    sidecar: SourceFile,
    extensions: Iterable[str],
) -> bool:
    """Return whether a sidecar's paired extension is in ``extensions``.

    Args:
        sidecar: XMP or GCD sidecar.
        extensions: Candidate media extensions.

    Returns:
        ``True`` for a matching paired extension. Generic sidecars do not match.
    """
    if sidecar.paired_extension is None:
        return False
    folded = {extension.casefold() for extension in extensions}
    return sidecar.paired_extension.casefold() in folded
