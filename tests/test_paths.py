from __future__ import annotations

from pathlib import Path

from piclab.digikam.models import Album, AlbumRoot, MediaItem
from piclab.digikam.paths import PathResolver, normalize_album_relative_path
from piclab.digikam.schema import ImageStatus, ItemCategory


def album_root(
    *,
    root_id: int = 1,
    label: str | None = "workspace",
    specific_path: str | None = "/photos/workspace",
) -> AlbumRoot:
    return AlbumRoot(
        id=root_id,
        label=label,
        status=0,
        type=1,
        identifier=f"volumeid:{root_id}",
        specific_path=specific_path,
        case_sensitivity=0,
    )


def album(
    *,
    album_id: int = 1,
    root_id: int = 1,
    relative_path: str = "/",
) -> Album:
    return Album(
        id=album_id,
        album_root_id=root_id,
        relative_path=relative_path,
    )


def item(
    *,
    item_id: int = 1,
    album_id: int | None = 1,
    name: str = "photo.jpg",
) -> MediaItem:
    return MediaItem(
        id=item_id,
        album_id=album_id,
        name=name,
        status=ImageStatus.VISIBLE,
        category=ItemCategory.IMAGE,
        modification_date=None,
        file_size=None,
        unique_hash=None,
        manual_order=None,
    )


def test_root_and_album_paths() -> None:
    root = album_root()
    resolver = PathResolver([root])

    assert resolver.roots == (root,)
    assert resolver.get_root(1) is root
    assert resolver.get_root(2) is None
    assert resolver.root_path(root) == Path("/photos/workspace")
    assert resolver.album_path(album()) == Path("/photos/workspace")
    assert resolver.album_path(album(relative_path="/trips/Goa")) == Path(
        "/photos/workspace/trips/Goa"
    )


def test_root_without_specific_path_has_no_path() -> None:
    root = album_root(specific_path=None)
    resolver = PathResolver([root])

    assert resolver.root_path(root) is None
    assert resolver.album_path(album()) is None
    assert resolver.item_path(item(), album()) is None


def test_item_path_requires_album() -> None:
    resolver = PathResolver([album_root()])

    assert resolver.item_path(item(), None) is None
    assert resolver.item_path(item(album_id=None), album()) is None
    assert resolver.item_path(item(), album(relative_path="/trips/Goa")) == Path(
        "/photos/workspace/trips/Goa/photo.jpg"
    )


def test_unknown_root_has_no_album_path() -> None:
    resolver = PathResolver([album_root()])

    assert resolver.album_path(album(root_id=99)) is None


def test_root_override_by_id(tmp_path: Path) -> None:
    override = tmp_path / "library"
    resolver = PathResolver([album_root()], overrides={1: override})

    assert resolver.root_path(album_root()) == override


def test_root_override_by_label(tmp_path: Path) -> None:
    override = tmp_path / "library"
    resolver = PathResolver([album_root()], overrides={"workspace": override})

    assert resolver.root_path(album_root()) == override


def test_match_item_in_root_album() -> None:
    resolver = PathResolver([album_root()])

    match = resolver.match("/photos/workspace/photo.jpg")

    assert match is not None
    assert match.root.id == 1
    assert match.album_relative_path == "/"
    assert match.item_name == "photo.jpg"
    assert match.absolute_path == Path("/photos/workspace/photo.jpg")


def test_match_item_in_nested_album() -> None:
    resolver = PathResolver([album_root()])

    match = resolver.match("/photos/workspace/trips/Goa/clip.mp4")

    assert match is not None
    assert match.album_relative_path == "/trips/Goa"
    assert match.item_name == "clip.mp4"


def test_match_uses_longest_root() -> None:
    outer = album_root(root_id=1, label="photos", specific_path="/photos")
    inner = album_root(root_id=2, label="workspace", specific_path="/photos/workspace")
    resolver = PathResolver([outer, inner])

    match = resolver.match("/photos/workspace/trips/Goa/clip.mp4")

    assert match is not None
    assert match.root.id == 2
    assert match.album_relative_path == "/trips/Goa"


def test_match_returns_none_for_unrelated_path() -> None:
    resolver = PathResolver([album_root()])

    assert resolver.match("/elsewhere/photo.jpg") is None


def test_match_returns_none_for_root_itself() -> None:
    resolver = PathResolver([album_root()])

    assert resolver.match("/photos/workspace") is None


def test_match_case_sensitivity_is_opt_in() -> None:
    resolver = PathResolver([album_root()])
    target = "/Photos/Workspace/trips/Goa/clip.mp4"

    assert resolver.match(target, case_sensitive=True) is None

    match = resolver.match(target, case_sensitive=False)

    assert match is not None
    assert match.album_relative_path == "/trips/Goa"
    assert match.item_name == "clip.mp4"


def test_match_supports_unicode_and_spaces() -> None:
    resolver = PathResolver([album_root()])

    match = resolver.match(
        "/photos/workspace/Album/Niharika-Shashank Engagement/"
        + "Gardenia Hotel Spa & Resort/photo 1.jpg"
    )

    assert match is not None
    assert match.album_relative_path == (
        "/Album/Niharika-Shashank Engagement/Gardenia Hotel Spa & Resort"
    )
    assert match.item_name == "photo 1.jpg"


def test_normalize_album_relative_path() -> None:
    assert normalize_album_relative_path("/") == "/"
    assert normalize_album_relative_path("") == "/"
    assert normalize_album_relative_path("trips/Goa") == "/trips/Goa"
    assert normalize_album_relative_path("/trips/Goa/") == "/trips/Goa"
