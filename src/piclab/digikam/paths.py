from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .models import Album, AlbumRoot, MediaItem


@dataclass(frozen=True, slots=True)
class PathMatch:
    root: AlbumRoot
    album_relative_path: str
    item_name: str
    absolute_path: Path


class PathResolver:
    def __init__(
        self,
        roots: Iterable[AlbumRoot],
        *,
        overrides: Mapping[int | str, str | Path] | None = None,
    ) -> None:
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
        return self._roots

    def get_root(self, root_id: int) -> AlbumRoot | None:
        return self._roots_by_id.get(root_id)

    def root_path(self, root: AlbumRoot) -> Path | None:
        override = self._overrides_by_id.get(root.id)
        if override is None and root.label:
            override = self._overrides_by_label.get(root.label)
        if override is not None:
            return override
        if not root.specific_path:
            return None
        return _normalize_root_path(Path(root.specific_path))

    def album_path(self, album: Album, root: AlbumRoot | None = None) -> Path | None:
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
    stripped = value.strip("/")
    return "/" + stripped if stripped else "/"


def _normalize_root_path(path: Path) -> Path:
    path = path.expanduser()
    return path if path.is_absolute() else path.absolute()


def _relative_parts(
    target: Path,
    base: Path,
    *,
    case_sensitive: bool,
) -> tuple[str, ...] | None:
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
