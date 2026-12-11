"""Canonical filenames, label sanitization, and sequence allocation."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from .errors import DestinationConflictError, WithinUnitCollisionError
from .models import (
    RAW_EXTENSIONS,
    ROLE_SORT_ORDER,
    AssetRole,
    AssetUnit,
    SourceFile,
)

ILLEGAL_LABEL_CHARACTERS: Final[frozenset[str]] = frozenset('<>:"/\\|?*')
"""Characters replaced when sanitizing a label."""

MAX_SEQUENCE: Final[int] = 999
"""Largest supported three-digit sequence."""

WHITESPACE_RE: Final[re.Pattern[str]] = re.compile(r"\s+")
DASH_RUN_RE: Final[re.Pattern[str]] = re.compile(r"-+")
SEQUENCE_RE_TEMPLATE: Final[str] = r"^{stem}_\d{{3}}(?:\.|$)"


@dataclass(frozen=True, slots=True)
class NamingRequest:
    """One unit that needs a canonical stem.

    Attributes:
        unit: Asset unit being named.
        timestamp: Capture timestamp for the unit.
        destination_directories: Every directory the unit writes to.
    """

    unit: AssetUnit
    timestamp: datetime
    destination_directories: tuple[Path, ...]


def sanitize_label(raw: str | None) -> str | None:
    """Turn a raw label into a safe directory-name component.

    Whitespace runs and filesystem-illegal characters become ``-``. Repeated
    dashes collapse, leading and trailing dashes are removed, and empty, ``.``,
    or ``..`` results become ``None``.

    Args:
        raw: Raw label from the database, or ``None``.

    Returns:
        The sanitized label, or ``None`` when nothing safe remains.
    """
    if raw is None:
        return None
    text = WHITESPACE_RE.sub("-", raw.strip())
    text = "".join(
        "-" if character in ILLEGAL_LABEL_CHARACTERS or ord(character) < 32 else character
        for character in text
    )
    text = DASH_RUN_RE.sub("-", text).strip("-")
    if not text or text in (".", ".."):
        return None
    return text


def format_stem(timestamp: datetime, sequence: int | None = None) -> str:
    """Return the canonical ``YYYYMMDD_HHMMSS[_xxx]`` stem.

    Args:
        timestamp: Capture timestamp in wall time.
        sequence: Optional sequence number from 1 through 999.

    Returns:
        The canonical stem.

    Raises:
        ValueError: If ``sequence`` is outside the supported range.
    """
    base = timestamp.strftime("%Y%m%d_%H%M%S")
    if sequence is None:
        return base
    if not 1 <= sequence <= MAX_SEQUENCE:
        raise ValueError(f"Sequence must be between 1 and {MAX_SEQUENCE}")
    return f"{base}_{sequence:03d}"


def normalize_media_extension(extension: str) -> str:
    """Lower-case non-raw media extensions and preserve raw extension case.

    Args:
        extension: Extension including the leading dot.

    Returns:
        The extension to use in a canonical name.
    """
    if extension.casefold() in RAW_EXTENSIONS:
        return extension
    return extension.casefold()


def member_suffix(source: SourceFile) -> str:
    """Return the role-specific canonical suffix for one source file.

    Args:
        source: Classified source file.

    Returns:
        A suffix beginning with ``.`` and containing the role and extension.
    """
    if source.role is AssetRole.RAW:
        return source.extension
    if source.role in (AssetRole.XMP, AssetRole.GCD):
        paired = (
            normalize_media_extension(source.paired_extension)
            if source.paired_extension is not None
            else ""
        )
        return f"{paired}.{source.role.value}"
    return normalize_media_extension(source.extension)


def role_marker(role: AssetRole) -> str | None:
    """Return the within-unit disambiguation marker for a media role.

    Args:
        role: File role.

    Returns:
        ``.edit``, ``.cam``, ``.raw``, or ``.media`` for media roles, and
        ``None`` for sidecars.
    """
    return {
        AssetRole.EDIT_EXPORT: ".edit",
        AssetRole.CAM_EXPORT: ".cam",
        AssetRole.RAW: ".raw",
        AssetRole.STANDARD_MEDIA: ".media",
    }.get(role)


def insert_role_marker(suffix: str, marker: str | None) -> str:
    """Insert a role marker before the final extension.

    Args:
        suffix: Existing suffix including extensions.
        marker: Marker such as ``.cam``, or ``None`` to leave the suffix alone.

    Returns:
        The suffix with the marker inserted.
    """
    if not marker:
        return suffix
    index = suffix.rfind(".")
    if index < 0:
        return suffix + marker
    return suffix[:index] + marker + suffix[index:]


def assign_unit_filenames(
    stem: str,
    unit: AssetUnit,
    destinations: Mapping[SourceFile, Iterable[Path]],
) -> dict[SourceFile, str]:
    """Assign one canonical filename to every member of a unit.

    When two members would land on the same name in the same directory, the
    primary display role keeps the bare name and the others receive a role
    marker.

    Args:
        stem: Canonical stem for the unit.
        unit: Unit whose members are being named.
        destinations: Destination directories for each member.

    Returns:
        A mapping from source member to canonical filename.

    Raises:
        WithinUnitCollisionError: If two members share a role and suffix.
    """
    suffixes = {source: member_suffix(source) for source in unit.files}
    groups: dict[tuple[str, str], list[SourceFile]] = defaultdict(list)
    for source in unit.files:
        for directory in dict.fromkeys(destinations.get(source, ())):
            groups[(str(directory), suffixes[source].casefold())].append(source)

    marked: set[SourceFile] = set()
    for group in groups.values():
        unique = list(dict.fromkeys(group))
        if len(unique) < 2:
            continue
        role_suffixes = {(source.role, suffixes[source].casefold()) for source in unique}
        if len(role_suffixes) < len(unique):
            raise WithinUnitCollisionError(
                f"Asset unit {unit.source_stem!r} has duplicate role and extension members"
            )
        primary = min(
            unique,
            key=lambda source: (
                ROLE_SORT_ORDER[source.role],
                source.name.casefold(),
                source.name,
            ),
        )
        marked.update(source for source in unique if source is not primary)

    names: dict[SourceFile, str] = {}
    for source in unit.files:
        marker = role_marker(source.role) if source in marked else None
        if source in marked and marker is None:
            raise WithinUnitCollisionError(
                f"Asset unit {unit.source_stem!r} cannot disambiguate {source.name}"
            )
        names[source] = stem + insert_role_marker(suffixes[source], marker)
    return names


def allocate_stems(requests: Iterable[NamingRequest]) -> dict[AssetUnit, str]:
    """Allocate a canonical stem for every unit.

    Units sharing a capture second always receive sequences, beginning at
    ``_001``. A lone unit keeps a bare stem unless existing sequenced files
    require the next free sequence; an existing bare stem is a conflict.

    Args:
        requests: Naming requests in any order.

    Returns:
        A mapping from unit to canonical stem.

    Raises:
        DestinationConflictError: If an existing bare stem is occupied, no
            sequence is free, or a second has too many units.
    """
    requested = list(requests)
    snapshots = _destination_snapshots(requested)
    grouped: dict[tuple[int, int, int, int, int, int], list[NamingRequest]] = defaultdict(list)
    for request in requested:
        grouped[_second_key(request.timestamp)].append(request)

    allocated: dict[AssetUnit, str] = {}
    for second in sorted(grouped):
        group = sorted(grouped[second], key=lambda request: request.unit.sort_key)
        if len(group) > MAX_SEQUENCE:
            second_text = format_stem(group[0].timestamp)
            raise DestinationConflictError(
                f"More than {MAX_SEQUENCE} units share capture second {second_text}"
            )
        if len(group) > 1:
            planned: dict[Path, set[str]] = defaultdict(set)
            for request in group:
                stem = _next_free_sequence(request, snapshots, planned)
                allocated[request.unit] = stem
                for directory in request.destination_directories:
                    planned[directory].add(stem.casefold())
            continue

        request = group[0]
        bare = format_stem(request.timestamp)
        if _stem_conflicts(bare, request.destination_directories, snapshots):
            directories = _format_directories(request.destination_directories)
            raise DestinationConflictError(
                f"Destination stem is already occupied: {bare} in {directories}"
            )
        if _has_sequenced_occupancy(bare, request.destination_directories, snapshots):
            allocated[request.unit] = _next_free_sequence(request, snapshots, {})
        else:
            allocated[request.unit] = bare

    return allocated


@dataclass(frozen=True, slots=True)
class _DestinationSnapshot:
    """Names already present in a destination directory."""

    entries: tuple[str, ...]
    case_insensitive: bool


def _destination_snapshots(
    requests: Iterable[NamingRequest],
) -> dict[Path, _DestinationSnapshot]:
    """Capture existing names for every destination directory."""
    directories = {
        directory for request in requests for directory in request.destination_directories
    }
    return {directory: _snapshot(directory) for directory in directories}


def _snapshot(directory: Path) -> _DestinationSnapshot:
    """Read one destination directory without mutating it."""
    try:
        entries = tuple(entry.name for entry in directory.iterdir())
    except OSError:
        entries = ()
    return _DestinationSnapshot(entries=entries, case_insensitive=_is_case_insensitive(directory))


def _is_case_insensitive(directory: Path) -> bool:
    """Probe the nearest existing ancestor for case-insensitive names."""
    probe = directory
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    if not probe.is_dir():
        return False
    try:
        entries = tuple(probe.iterdir())
    except OSError:
        return False
    for entry in entries:
        swapped = entry.name.swapcase()
        if swapped == entry.name:
            continue
        variant = probe / swapped
        if variant.exists():
            try:
                if variant.samefile(entry):
                    return True
            except OSError:
                continue
    return False


def _stem_conflicts(
    stem: str,
    directories: Iterable[Path],
    snapshots: Mapping[Path, _DestinationSnapshot],
) -> bool:
    """Return whether a bare stem already names a file or folder."""
    for directory in directories:
        snapshot = snapshots[directory]
        if any(
            _name_matches_stem(name, stem, snapshot.case_insensitive) for name in snapshot.entries
        ):
            return True
    return False


def _has_sequenced_occupancy(
    bare: str,
    directories: Iterable[Path],
    snapshots: Mapping[Path, _DestinationSnapshot],
) -> bool:
    """Return whether any ``bare_NNN`` name already exists."""
    for directory in directories:
        snapshot = snapshots[directory]
        if any(
            _name_is_sequenced(name, bare, snapshot.case_insensitive) for name in snapshot.entries
        ):
            return True
    return False


def _next_free_sequence(
    request: NamingRequest,
    snapshots: Mapping[Path, _DestinationSnapshot],
    planned: Mapping[Path, set[str]],
) -> str:
    """Return the first sequence stem free in every destination."""
    for sequence in range(1, MAX_SEQUENCE + 1):
        stem = format_stem(request.timestamp, sequence)
        if _stem_is_free(stem, request.destination_directories, snapshots, planned):
            return stem
    directories = _format_directories(request.destination_directories)
    raise DestinationConflictError(
        f"No free sequence for {format_stem(request.timestamp)} in {directories}"
    )


def _stem_is_free(
    stem: str,
    directories: Iterable[Path],
    snapshots: Mapping[Path, _DestinationSnapshot],
    planned: Mapping[Path, set[str]],
) -> bool:
    """Return whether a candidate stem is free in every destination."""
    folded = stem.casefold()
    for directory in directories:
        if folded in planned.get(directory, set()):
            return False
        snapshot = snapshots[directory]
        if any(
            _name_matches_stem(name, stem, snapshot.case_insensitive) for name in snapshot.entries
        ):
            return False
    return True


def _name_matches_stem(name: str, stem: str, case_insensitive: bool) -> bool:
    """Return whether a name equals a stem or extends it with a dot."""
    if case_insensitive:
        name = name.casefold()
        stem = stem.casefold()
    return name == stem or name.startswith(stem + ".")


def _name_is_sequenced(name: str, bare: str, case_insensitive: bool) -> bool:
    """Return whether a name is ``bare`` followed by a three-digit sequence."""
    flags = re.IGNORECASE if case_insensitive else 0
    pattern = SEQUENCE_RE_TEMPLATE.format(stem=re.escape(bare))
    return re.match(pattern, name, flags) is not None


def _second_key(timestamp: datetime) -> tuple[int, int, int, int, int, int]:
    """Return the wall-time second used to group units."""
    return (
        timestamp.year,
        timestamp.month,
        timestamp.day,
        timestamp.hour,
        timestamp.minute,
        timestamp.second,
    )


def _format_directories(directories: Iterable[Path]) -> str:
    """Return a readable list of destination directories."""
    return ", ".join(str(directory) for directory in directories)
