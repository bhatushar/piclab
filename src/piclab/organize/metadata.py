"""Resolve asset-unit metadata from the digiKam database.

The organizer treats the database as the only metadata source. This module
builds a path index for the album root that contains the workspace, resolves
timestamps, Collection membership, and label candidates for each unit, and
reports disagreements instead of guessing.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import ClassVar, Final

from piclab.digikam import DigiKamDatabase
from piclab.digikam.models import AlbumRoot, MediaItem, Tag
from piclab.digikam.schema import ImageStatus

from .errors import AmbiguousMetadataError, MetadataNotFoundError
from .models import AssetUnit, SourceFile, UnitMetadata

COLLECTION_TAG_NAME: Final[str] = "Collection"
"""Leaf tag name that marks a collection unit."""

ALBUM_TAG_ROOT: Final[str] = "Album"
"""Root tag name whose leaf labels are album labels."""

EVENT_TAG_ROOT: Final[str] = "Event"
"""Root tag name whose leaf labels are event labels."""


class DatabasePathIndex:
    """Map absolute media paths to digiKam rows with a casefold fallback.

    Attributes:
        items: Database items with resolved paths.
    """

    __slots__: ClassVar[tuple[str, ...]] = ("_exact", "_folded")

    _exact: dict[Path, MediaItem]
    _folded: dict[str, tuple[MediaItem, ...]]

    def __init__(self, items: Iterable[MediaItem]) -> None:
        """Build an index from resolved database items.

        Args:
            items: Items whose ``path`` attribute may be populated.

        Raises:
            AmbiguousMetadataError: If two rows resolve to the same absolute
                path.
        """
        exact: dict[Path, MediaItem] = {}
        folded: dict[str, list[MediaItem]] = defaultdict(list)
        for item in items:
            if item.path is None:
                continue
            path = _normalize_path(item.path)
            if path in exact:
                raise AmbiguousMetadataError(f"Duplicate database rows for path {path}")
            exact[path] = item
            folded[str(path).casefold()].append(item)
        self._exact = exact
        self._folded = {key: tuple(value) for key, value in folded.items()}

    @classmethod
    def from_database(cls, db: DigiKamDatabase, root: str | Path) -> DatabasePathIndex:
        """Load visible items for the album root that contains ``root``.

        Args:
            db: Open read-only digiKam database.
            root: Workspace root.

        Returns:
            A path index for the containing album root.

        Raises:
            MetadataNotFoundError: If no album root contains ``root``.
            AmbiguousMetadataError: If two rows resolve to the same path.
        """
        album_root = find_album_root(db, root)
        albums = db.albums.list_albums(root_id=album_root.id)
        items = [
            item
            for album in albums
            for item in db.items.find(album_id=album.id, status=ImageStatus.VISIBLE)
        ]
        return cls(items)

    def find(self, path: str | Path) -> MediaItem | None:
        """Return the database item for a path, if one exists.

        Exact matches win. A casefold fallback supports case-insensitive
        filesystems.

        Args:
            path: Absolute source path.

        Returns:
            The matching item, or ``None``.

        Raises:
            AmbiguousMetadataError: If the casefold fallback matches multiple
                rows.
        """
        key = _normalize_path(path)
        item = self._exact.get(key)
        if item is not None:
            return item
        matches = self._folded.get(str(key).casefold(), ())
        if len(matches) > 1:
            paths = ", ".join(str(match.path) for match in matches)
            raise AmbiguousMetadataError(f"Path {key} matches multiple database rows: {paths}")
        return matches[0] if matches else None


def find_album_root(db: DigiKamDatabase, root: str | Path) -> AlbumRoot:
    """Return the most specific album root that contains ``root``.

    Args:
        db: Open read-only digiKam database.
        root: Workspace root.

    Returns:
        The containing album root.

    Raises:
        MetadataNotFoundError: If no configured album root contains the
            workspace.
    """
    target = _normalize_path(root)
    roots: list[tuple[AlbumRoot, Path]] = []
    for album_root in db.paths.roots:
        base = db.paths.root_path(album_root)
        if base is not None:
            roots.append((album_root, _normalize_path(base)))
    exact = [
        (album_root, base) for album_root, base in roots if _is_within(target, base, folded=False)
    ]
    candidates = exact or [
        (album_root, base) for album_root, base in roots if _is_within(target, base, folded=True)
    ]
    if not candidates:
        known = ", ".join(sorted({str(base) for _, base in roots})) or "none"
        message = (
            f"Workspace {target} is not inside a configured digiKam album root. "
            + f"Known roots: {known}"
        )
        raise MetadataNotFoundError(message)
    return max(candidates, key=lambda pair: len(pair[1].parts))[0]


def resolve_metadata(
    db: DigiKamDatabase,
    root: str | Path,
    units: Iterable[AssetUnit],
) -> dict[AssetUnit, UnitMetadata | None]:
    """Resolve metadata for every asset unit.

    Orphan units with no database-indexed member map to ``None``. Sidecars
    without database rows inherit the unit metadata.

    Args:
        db: Open read-only digiKam database.
        root: Workspace root.
        units: Discovered asset units.

    Returns:
        A mapping from unit to resolved metadata, or ``None`` for orphans.

    Raises:
        MetadataNotFoundError: If a media unit has no database member or a
            resolved member has no timestamp.
        AmbiguousMetadataError: If members disagree on capture time.
    """
    index = DatabasePathIndex.from_database(db, root)
    return {unit: _resolve_unit(db, index, unit) for unit in units}


def _resolve_unit(
    db: DigiKamDatabase,
    index: DatabasePathIndex,
    unit: AssetUnit,
) -> UnitMetadata | None:
    """Resolve metadata for one unit, or ``None`` for an orphan."""
    matches: list[tuple[SourceFile, MediaItem]] = []
    for source in unit.files:
        item = index.find(source.path)
        if item is not None:
            matches.append((source, item))

    if not matches:
        if unit.is_orphan:
            return None
        names = ", ".join(source.name for source in unit.files)
        raise MetadataNotFoundError(
            f"Asset unit {unit.source_stem!r} has no digiKam rows for: {names}"
        )

    matched_paths = {source.path for source, _ in matches}
    missing = tuple(source for source in unit.files if source.path not in matched_paths)
    timestamp = _unit_timestamp(db, unit, matches)
    tags = _unit_tags(db, [item.id for _, item in matches])

    return UnitMetadata(
        timestamp=timestamp,
        is_collection=tags.is_collection,
        album_labels=tags.album_labels,
        event_labels=tags.event_labels,
        item_ids=tuple(item.id for _, item in matches),
        missing_members=missing,
    )


def _unit_timestamp(
    db: DigiKamDatabase,
    unit: AssetUnit,
    matches: list[tuple[SourceFile, MediaItem]],
) -> datetime:
    """Return the common timestamp second for a unit."""
    infos = db.metadata.get_datetime_infos(item.id for _, item in matches)
    values: list[tuple[SourceFile, MediaItem, datetime]] = []
    for source, item in matches:
        info = infos.get(item.id)
        if info is None:
            raise MetadataNotFoundError(f"No capture timestamp for {source.name} (#{item.id})")
        values.append((source, item, info.wall_time))

    first_second = _wall_second(values[0][2])
    disagreements = [
        (source, item, value)
        for source, item, value in values
        if _wall_second(value) != first_second
    ]
    if disagreements:
        lines = [
            f"{source.name} (#{item.id}): {value.isoformat(sep=' ')}"
            for source, item, value in values
        ]
        raise AmbiguousMetadataError(
            f"Members of asset unit {unit.source_stem!r} disagree on capture time:\n"
            + "\n".join(lines)
        )
    return values[0][2]


@dataclass(frozen=True, slots=True)
class _UnitTags:
    """Aggregated tag facts for one unit."""

    is_collection: bool
    album_labels: tuple[str, ...]
    event_labels: tuple[str, ...]


def _unit_tags(db: DigiKamDatabase, item_ids: list[int]) -> _UnitTags:
    """Aggregate Collection membership and Album/Event labels."""
    by_item = db.metadata.get_tags_bulk(item_ids)
    is_collection = False
    album: set[str] = set()
    event: set[str] = set()

    for tags in by_item.values():
        for tag in tags:
            if tag.name == COLLECTION_TAG_NAME:
                is_collection = True
            root, leaf = _flat_label(tag)
            if root == ALBUM_TAG_ROOT:
                album.add(leaf)
            elif root == EVENT_TAG_ROOT:
                event.add(leaf)

    return _UnitTags(
        is_collection=is_collection,
        album_labels=_sorted_labels(album),
        event_labels=_sorted_labels(event),
    )


def _flat_label(tag: Tag) -> tuple[str | None, str]:
    """Return the root and leaf for a flat two-level label tag."""
    if len(tag.path) == 2 and tag.path[0] in (ALBUM_TAG_ROOT, EVENT_TAG_ROOT):
        return tag.path[0], tag.path[1]
    return None, ""


def _sorted_labels(labels: Iterable[str]) -> tuple[str, ...]:
    """Return labels in deterministic case-insensitive order."""
    return tuple(sorted(labels, key=lambda label: (label.casefold(), label)))


def _wall_second(value: datetime) -> datetime:
    """Drop timezone information and sub-second precision for comparison."""
    return value.replace(tzinfo=None, microsecond=0)


def _normalize_path(path: str | Path) -> Path:
    """Return an absolute, symlink-resolved path without requiring existence."""
    return Path(path).expanduser().resolve()


def _is_within(path: Path, base: Path, *, folded: bool) -> bool:
    """Return whether ``path`` is at or below ``base``."""
    if not folded:
        return path == base or path.is_relative_to(base)
    path_parts = tuple(part.casefold() for part in path.parts)
    base_parts = tuple(part.casefold() for part in base.parts)
    return len(path_parts) >= len(base_parts) and path_parts[: len(base_parts)] == base_parts
