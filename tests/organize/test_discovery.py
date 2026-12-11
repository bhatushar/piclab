from __future__ import annotations

from pathlib import Path

import pytest

from piclab.organize.discovery import classify_file, discover, group_units
from piclab.organize.errors import UnsupportedSourceError, WithinUnitCollisionError
from piclab.organize.models import AssetRole, AssetUnit, DiscoveryResult, SourceFile

from .factories import make_dir, write_file


def unit_by_stem(result: DiscoveryResult, stem: str) -> AssetUnit:
    matches = [unit for unit in result.units if unit.source_stem == stem]
    assert len(matches) == 1
    return matches[0]


@pytest.mark.parametrize("extension", [".jpg", ".jpeg", ".png", ".ARW"])
def test_greycard_files_are_edit_exports(workspace: Path, extension: str) -> None:
    path = write_file(workspace, f"capture.greycard{extension}")
    source = classify_file(path)

    assert source is not None
    assert source.role is AssetRole.EDIT_EXPORT
    assert source.source_stem == "capture"
    assert source.extension == extension


@pytest.mark.parametrize(
    ("name", "paired"),
    [
        ("capture.RAF.xmp", ".RAF"),
        ("capture.JPG.xmp", ".JPG"),
        ("capture.dng.gcd", ".dng"),
        ("capture.xmp", None),
        ("capture.gcd", None),
    ],
)
def test_sidecars_recover_paired_extension(
    workspace: Path,
    name: str,
    paired: str | None,
) -> None:
    source = classify_file(write_file(workspace, name))

    assert source is not None
    assert source.role in (AssetRole.XMP, AssetRole.GCD)
    assert source.source_stem == "capture"
    assert source.paired_extension == paired


def test_raw_and_media_pair_promotes_camera_export(workspace: Path) -> None:
    write_file(workspace, "capture.ARW")
    write_file(workspace, "capture.png")

    unit = unit_by_stem(discover(workspace), "capture")

    assert unit.files_with_role(AssetRole.RAW)
    camera = unit.files_with_role(AssetRole.CAM_EXPORT)
    assert [source.name for source in camera] == ["capture.png"]


def test_xmp_only_does_not_promote_media(workspace: Path) -> None:
    write_file(workspace, "phone.jpg")
    write_file(workspace, "phone.xmp")

    unit = unit_by_stem(discover(workspace), "phone")

    standard = unit.files_with_role(AssetRole.STANDARD_MEDIA)
    assert [source.name for source in standard] == ["phone.jpg"]
    assert not unit.files_with_role(AssetRole.CAM_EXPORT)


def test_two_media_candidates_promote_to_camera_exports(workspace: Path) -> None:
    write_file(workspace, "capture.jpg")
    write_file(workspace, "capture.mp4")

    unit = unit_by_stem(discover(workspace), "capture")

    camera = unit.files_with_role(AssetRole.CAM_EXPORT)
    assert {source.name for source in camera} == {"capture.jpg", "capture.mp4"}


def test_sidecar_only_unit_is_orphan(workspace: Path) -> None:
    write_file(workspace, "lost.xmp")
    write_file(workspace, "lost.gcd")

    result = discover(workspace)

    assert [unit.source_stem for unit in result.orphan_units] == ["lost"]
    assert result.orphan_units[0].is_orphan


def test_output_roots_are_excluded_by_absolute_path(workspace: Path) -> None:
    write_file(workspace, "library/hidden.jpg")
    write_file(workspace, "collection/hidden.jpg")
    write_file(workspace, ".piclab-organize/journal.json")
    write_file(workspace, "incoming/visible.jpg")

    result = discover(workspace)

    assert [unit.source_stem for unit in result.units] == ["visible"]


def test_root_named_library_is_accepted(tmp_path: Path) -> None:
    root = tmp_path / "library"
    write_file(root, "library/nested.jpg")
    write_file(root, "incoming/visible.jpg")

    result = discover(root)

    assert result.root == root.resolve()
    assert [unit.source_stem for unit in result.units] == ["visible"]


def test_hidden_entries_and_unknown_files_are_skipped(workspace: Path) -> None:
    write_file(workspace, ".hidden.jpg")
    write_file(workspace, "nested/.hidden.jpg")
    write_file(workspace, ".DS_Store")
    write_file(workspace, "notes.txt")
    write_file(workspace, "visible.jpg")

    result = discover(workspace)

    assert [unit.source_stem for unit in result.units] == ["visible"]
    assert [path.name for path in result.unknown_files] == ["notes.txt"]


def test_symlinked_files_and_directories_are_skipped(
    workspace: Path,
    tmp_path: Path,
) -> None:
    target = write_file(tmp_path / "external", "outside.jpg")
    (workspace / "linked.jpg").symlink_to(target)
    external_dir = make_dir(tmp_path / "external", "nested")
    write_file(external_dir, "inside.jpg")
    (workspace / "linked-dir").symlink_to(external_dir, target_is_directory=True)
    write_file(workspace, "visible.jpg")

    result = discover(workspace)

    assert [unit.source_stem for unit in result.units] == ["visible"]


def test_duplicate_role_and_extension_aborts(workspace: Path) -> None:
    members = [
        SourceFile(
            path=workspace / "capture.jpg",
            role=AssetRole.STANDARD_MEDIA,
            source_stem="capture",
            extension=".jpg",
        ),
        SourceFile(
            path=workspace / "capture.JPG",
            role=AssetRole.STANDARD_MEDIA,
            source_stem="capture",
            extension=".JPG",
        ),
    ]

    with pytest.raises(WithinUnitCollisionError):
        group_units(members)


def test_missing_workspace_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedSourceError):
        discover(tmp_path / "missing")


def test_file_workspace_is_rejected(workspace: Path) -> None:
    path = write_file(workspace, "file.txt")

    with pytest.raises(UnsupportedSourceError):
        discover(path)
