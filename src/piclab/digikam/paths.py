"""Resolve digiKam album and item paths on the filesystem.

digiKam stores an album root and album-relative paths. This module maps those
values to absolute paths and matches filesystem paths back to database rows.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .models import Album, AlbumRoot, MediaItem


@dataclass(frozen=True, slots=True)
class PathMatch:
    """A filesystem path decomposed into database lookup parts."""

    root: AlbumRoot
    album_relative_path: str
    item_name: str
    absolute_path: Path


class PathResolver:
    """Resolve album roots, albums, items, and absolute paths.

    Root paths can be overridden by id or label. When matching a path, the
    longest matching root wins, so nested roots behave predictably.
    """

    _roots: tuple[AlbumRoot, ...]
    _roots_by_id: dict[int, AlbumRoot]

    def __init__(
        self,
        roots: Iterable[AlbumRoot],
        *,
        overrides: Mapping[int | str, str | Path] | None = None,
    ) -> None:
        """Store roots and optional path overrides.

        Args:
            roots: Album roots read from the database.
            overrides: Replacement root paths keyed by root id or label.
        """
        self._roots = tuple(roots)
        self._roots_by_id = {root.id: root for root in self._roots}
        self._overrides_by_id: dict[int, Path] = {}
        self._overrides_by_label: dict[str, Path] = {}

        for key, value in (overrides or {}).items():
            path = _normalize_root_path(Path(value))
            if isinstance(key, int):
                self._overrides_by_id[key] = path
            else:
                self._overrides_by_label[key] = path

    @property
    def roots(self) -> tuple[AlbumRoot, ...]:
        """Return the configured album roots."""
        return self._roots

    def get_root(self, root_id: int) -> AlbumRoot | None:
        """Return a root by id, or ``None``."""
        return self._roots_by_id.get(root_id)

    def root_path(self, root: AlbumRoot) -> Path | None:
        """Return the filesystem path for a root.

        Overrides are matched by id first, then by label. A root without a
        specific path and without an override resolves to ``None``.
        """
        override = self._overrides_by_id.get(root.id)
        if override is None and root.label:
            override = self._overrides_by_label.get(root.label)
        if override is not None:
            return override
        if not root.specific_path:
            return None
        return _normalize_root_path(Path(root.specific_path))

    def album_path(self, album: Album, root: AlbumRoot | None = None) -> Path | None:
        """Return the absolute path for an album, or ``None``."""
        root = root or self._roots_by_id.get(album.album_root_id)
        if root is None:
            return None
        base = self.root_path(root)
        if base is None:
            return None
        relative = album.relative_path.strip("/")
        return base / relative if relative else base

    def item_path(
        self,
        item: MediaItem,
        album: Album | None,
        root: AlbumRoot | None = None,
    ) -> Path | None:
        """Return the absolute path for an item, or ``None``.

        Items without an album, such as many trashed items, cannot be resolved
        and return ``None``.
        """
        if item.album_id is None or album is None:
            return None
        base = self.album_path(album, root)
        return base / item.name if base is not None else None

    def match(
        self,
        path: str | Path,
        *,
        case_sensitive: bool = True,
        resolve_symlinks: bool = False,
    ) -> PathMatch | None:
        """Decompose an absolute path into root, album, and item parts.

        Args:
            path: Filesystem path to match.
            case_sensitive: Compare path components case-sensitively.
            resolve_symlinks: Resolve the target before matching.

        Returns:
            A :class:`PathMatch`, or ``None`` if no root contains the path.
        """
        target = Path(path).expanduser()
        if not target.is_absolute():
            target = target.absolute()
        if resolve_symlinks:
            target = target.resolve()
        target = Path(os.path.normpath(str(target)))

        best: tuple[Path, AlbumRoot, tuple[str, ...]] | None = None
        for root in self._roots:
            base = self.root_path(root)
            if base is None:
                continue
            base = Path(os.path.normpath(str(base)))
            relative_parts = _relative_parts(target, base, case_sensitive=case_sensitive)
            if relative_parts is None:
                continue
            # Prefer the most specific root when roots are nested.
            if best is None or len(base.parts) > len(best[0].parts):
                best = (base, root, relative_parts)

        if best is None:
            return None

        _base, root, relative_parts = best
        if not relative_parts:
            return None

        *album_parts, item_name = relative_parts
        album_relative_path = "/" + "/".join(album_parts) if album_parts else "/"
        return PathMatch(
            root=root,
            album_relative_path=album_relative_path,
            item_name=item_name,
            absolute_path=target,
        )


def normalize_album_relative_path(value: str) -> str:
    """Normalize an album path to a leading slash and no trailing slash."""
    stripped = value.strip("/")
    return "/" + stripped if stripped else "/"


def _normalize_root_path(path: Path) -> Path:
    """Expand ``~`` and make a root path absolute without resolving symlinks."""
    path = path.expanduser()
    return path if path.is_absolute() else path.absolute()


def _relative_parts(
    target: Path,
    base: Path,
    *,
    case_sensitive: bool,
) -> tuple[str, ...] | None:
    """Return the path parts below ``base``, or ``None`` if outside it."""
    target_parts = target.parts
    base_parts = base.parts
    if len(target_parts) < len(base_parts):
        return None
    if case_sensitive:
        if target_parts[: len(base_parts)] != base_parts:
            return None
    else:
        if tuple(part.casefold() for part in target_parts[: len(base_parts)]) != tuple(
            part.casefold() for part in base_parts
        ):
            return None
    return target_parts[len(base_parts) :]
