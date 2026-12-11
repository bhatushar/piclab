from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from piclab.organize.discovery import classify_file
from piclab.organize.errors import DestinationConflictError, WithinUnitCollisionError
from piclab.organize.models import AssetRole, AssetUnit, SourceFile
from piclab.organize.naming import (
    NamingRequest,
    allocate_stems,
    assign_unit_filenames,
    format_stem,
    insert_role_marker,
    member_suffix,
    normalize_media_extension,
    role_marker,
    sanitize_label,
)

TIMESTAMP = datetime(2026, 12, 10, 16, 30, 12)
STEM = "20261210_163012"


def source(
    name: str,
    role: AssetRole,
    *,
    stem: str = "capture",
    paired: str | None = None,
) -> SourceFile:
    path = Path("/source") / name
    return SourceFile(
        path=path,
        role=role,
        source_stem=stem,
        extension=path.suffix,
        paired_extension=paired,
    )


def unit(*files: SourceFile, parent: str = "/source", stem: str = "capture") -> AssetUnit:
    return AssetUnit(parent=Path(parent), source_stem=stem, files=files)


def request(
    asset_unit: AssetUnit,
    *directories: Path,
    timestamp: datetime = TIMESTAMP,
) -> NamingRequest:
    return NamingRequest(
        unit=asset_unit,
        timestamp=timestamp,
        destination_directories=tuple(directories),
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("  Goa Trip  ", "Goa-Trip"),
        ("a/b:c", "a-b-c"),
        ("a---b", "a-b"),
        ("-trim-", "trim"),
        ("   ", None),
        (".", None),
        ("..", None),
        ("A\tB", "A-B"),
    ],
)
def test_sanitize_label(raw: str | None, expected: str | None) -> None:
    assert sanitize_label(raw) == expected


def test_format_stem_without_and_with_sequence() -> None:
    assert format_stem(TIMESTAMP) == STEM
    assert format_stem(TIMESTAMP, 1) == f"{STEM}_001"
    assert format_stem(TIMESTAMP, 999) == f"{STEM}_999"


def test_format_stem_rejects_invalid_sequence() -> None:
    with pytest.raises(ValueError):
        format_stem(TIMESTAMP, 0)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("capture.ARW", ".ARW"),
        ("capture.JPG", ".jpg"),
        ("capture.greycard.JPG", ".jpg"),
        ("capture.greycard.ARW", ".ARW"),
        ("capture.ARW.xmp", ".ARW.xmp"),
        ("capture.JPG.xmp", ".jpg.xmp"),
        ("capture.xmp", ".xmp"),
        ("capture.dng.gcd", ".dng.gcd"),
        ("capture.gcd", ".gcd"),
    ],
)
def test_member_suffix(name: str, expected: str) -> None:
    classified = classify_file(Path(name))
    assert classified is not None
    assert member_suffix(classified) == expected


def test_extension_normalization() -> None:
    assert normalize_media_extension(".ARW") == ".ARW"
    assert normalize_media_extension(".JPG") == ".jpg"


def test_role_markers_and_insertion() -> None:
    assert role_marker(AssetRole.CAM_EXPORT) == ".cam"
    assert role_marker(AssetRole.XMP) is None
    assert insert_role_marker(".jpg", ".cam") == ".cam.jpg"
    assert insert_role_marker(".ARW", ".raw") == ".raw.ARW"
    assert insert_role_marker(".jpg", None) == ".jpg"


def test_edit_and_camera_collision_adds_marker(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    asset_unit = unit(edit, camera)

    names = assign_unit_filenames(STEM, asset_unit, {edit: [tmp_path], camera: [tmp_path]})

    assert names[edit] == f"{STEM}.jpg"
    assert names[camera] == f"{STEM}.cam.jpg"


def test_edit_and_raw_collision_adds_raw_marker(tmp_path: Path) -> None:
    edit = source("capture.greycard.dng", AssetRole.EDIT_EXPORT)
    raw = source("capture.dng", AssetRole.RAW)
    asset_unit = unit(edit, raw)

    names = assign_unit_filenames(STEM, asset_unit, {edit: [tmp_path], raw: [tmp_path]})

    assert names[edit] == f"{STEM}.dng"
    assert names[raw] == f"{STEM}.raw.dng"


def test_same_suffix_in_different_directories_needs_no_marker(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    asset_unit = unit(edit, camera)

    names = assign_unit_filenames(
        STEM,
        asset_unit,
        {edit: [tmp_path / "edit"], camera: [tmp_path / "camera"]},
    )

    assert names[edit] == f"{STEM}.jpg"
    assert names[camera] == f"{STEM}.jpg"


def test_duplicate_role_and_suffix_in_one_directory_aborts(tmp_path: Path) -> None:
    first = source("capture.jpg", AssetRole.CAM_EXPORT)
    second = source("capture.JPG", AssetRole.CAM_EXPORT)
    asset_unit = AssetUnit(
        parent=Path("/source"),
        source_stem="capture",
        files=(first, second),
    )

    with pytest.raises(WithinUnitCollisionError):
        assign_unit_filenames(STEM, asset_unit, {first: [tmp_path], second: [tmp_path]})


def test_single_unit_uses_bare_stem(tmp_path: Path) -> None:
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    stems = allocate_stems([request(asset_unit, tmp_path)])

    assert stems[asset_unit] == STEM


def test_units_sharing_a_second_are_all_sequenced(tmp_path: Path) -> None:
    first = unit(source("z.jpg", AssetRole.STANDARD_MEDIA, stem="z"), stem="z")
    second = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")

    stems = allocate_stems([request(first, tmp_path), request(second, tmp_path)])

    assert stems[first] == f"{STEM}_002"
    assert stems[second] == f"{STEM}_001"


def test_existing_bare_stem_aborts(tmp_path: Path) -> None:
    (tmp_path / f"{STEM}.jpg").write_bytes(b"occupied")
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    with pytest.raises(DestinationConflictError):
        allocate_stems([request(asset_unit, tmp_path)])


def test_existing_dot_boundary_aborts(tmp_path: Path) -> None:
    (tmp_path / f"{STEM}.preview").write_bytes(b"occupied")
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    with pytest.raises(DestinationConflictError):
        allocate_stems([request(asset_unit, tmp_path)])


def test_existing_sequenced_name_allocates_next_sequence(tmp_path: Path) -> None:
    (tmp_path / f"{STEM}_001.jpg").write_bytes(b"occupied")
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    stems = allocate_stems([request(asset_unit, tmp_path)])

    assert stems[asset_unit] == f"{STEM}_002"


def test_sequence_must_be_free_in_every_destination(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (second / f"{STEM}_001.jpg").write_bytes(b"occupied")
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    stems = allocate_stems([request(asset_unit, first, second)])

    assert stems[asset_unit] == f"{STEM}_002"


def test_group_skips_occupied_sequence_for_all_units(tmp_path: Path) -> None:
    (tmp_path / f"{STEM}_001.jpg").write_bytes(b"occupied")
    first = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")
    second = unit(source("b.jpg", AssetRole.STANDARD_MEDIA, stem="b"), stem="b")

    stems = allocate_stems([request(first, tmp_path), request(second, tmp_path)])

    assert stems[first] == f"{STEM}_002"
    assert stems[second] == f"{STEM}_003"


def test_more_than_999_units_in_a_second_abort(tmp_path: Path) -> None:
    requests = [
        request(
            unit(
                source(f"capture{index}.jpg", AssetRole.STANDARD_MEDIA, stem=f"capture{index}"),
                stem=f"capture{index}",
            ),
            tmp_path,
        )
        for index in range(1000)
    ]

    with pytest.raises(DestinationConflictError):
        allocate_stems(requests)
