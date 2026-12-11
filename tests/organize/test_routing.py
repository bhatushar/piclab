from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from piclab.organize.errors import (
    DestinationConflictError,
    InteractionRequiredError,
    MissingFinalExportError,
)
from piclab.organize.models import AssetRole, AssetUnit, SourceFile
from piclab.organize.routing import (
    existing_day_entries,
    existing_event_directories,
    final_export_candidates,
    library_day_directory,
    library_month_directory,
    master_files,
    month_folder_name,
    plan_library_day_folder,
    resolve_event_directory,
    select_final_export,
    xmp_follows_export,
)

DAY = date(2026, 12, 10)


def source(
    name: str,
    role: AssetRole,
    *,
    stem: str = "capture",
    paired: str | None = None,
) -> SourceFile:
    path = Path("/workspace") / name
    return SourceFile(
        path=path,
        role=role,
        source_stem=stem,
        extension=path.suffix,
        paired_extension=paired,
    )


def unit(*files: SourceFile, stem: str = "capture") -> AssetUnit:
    return AssetUnit(parent=Path("/workspace"), source_stem=stem, files=files)


def test_month_and_library_day_paths(tmp_path: Path) -> None:
    assert month_folder_name(DAY) == "12_December"
    assert library_month_directory(tmp_path, DAY) == (tmp_path / "library" / "2026" / "12_December")
    assert library_day_directory(tmp_path, DAY, None) == (
        tmp_path / "library" / "2026" / "12_December" / "10"
    )
    assert library_day_directory(tmp_path, DAY, "Goa") == (
        tmp_path / "library" / "2026" / "12_December" / "10_Goa"
    )


def test_day_folder_is_created_under_root_named_library(tmp_path: Path) -> None:
    root = tmp_path / "library"

    assert (
        library_day_directory(root, DAY, None) == root / "library" / "2026" / "12_December" / "10"
    )


def test_existing_day_entries_match_only_the_day(tmp_path: Path) -> None:
    month = library_month_directory(tmp_path, DAY)
    (month / "10").mkdir(parents=True)
    (month / "10_Goa").mkdir()
    (month / "11_Other").mkdir()

    names = [entry.name for entry in existing_day_entries(tmp_path, DAY)]

    assert names == ["10", "10_Goa"]


def test_single_existing_day_folder_is_reused(tmp_path: Path) -> None:
    existing = library_day_directory(tmp_path, DAY, "Old")
    existing.mkdir(parents=True)

    resolved = plan_library_day_folder(tmp_path, DAY, "Old")

    assert resolved.directory == existing
    assert resolved.rename_from is None


def test_existing_day_folder_is_renamed_when_label_changes(tmp_path: Path) -> None:
    existing = library_day_directory(tmp_path, DAY, "Old")
    existing.mkdir(parents=True)

    resolved = plan_library_day_folder(tmp_path, DAY, "New")

    assert resolved.directory == library_day_directory(tmp_path, DAY, "New")
    assert resolved.rename_from == existing


def test_multiple_existing_day_folders_abort(tmp_path: Path) -> None:
    month = library_month_directory(tmp_path, DAY)
    (month / "10_One").mkdir(parents=True)
    (month / "10_Two").mkdir()

    with pytest.raises(DestinationConflictError):
        plan_library_day_folder(tmp_path, DAY, None)


def test_day_target_file_aborts(tmp_path: Path) -> None:
    month = library_month_directory(tmp_path, DAY)
    month.mkdir(parents=True)
    (month / "10_Goa").write_bytes(b"file")

    with pytest.raises(DestinationConflictError):
        plan_library_day_folder(tmp_path, DAY, "Goa")


def test_event_directory_creation_uses_earliest_date(tmp_path: Path) -> None:
    target = resolve_event_directory(tmp_path, 2026, "Trip", date(2026, 3, 4))

    assert target == tmp_path / "collection" / "2026" / "2026-03-04_Trip"


def test_event_directory_uses_misc_folder_without_label(tmp_path: Path) -> None:
    target = resolve_event_directory(tmp_path, 2026, None, DAY)

    assert target == tmp_path / "collection" / "2026" / "2026_Misc"


def test_single_existing_event_directory_is_reused(tmp_path: Path) -> None:
    existing = tmp_path / "collection" / "2026" / "2026-01-01_Trip"
    existing.mkdir(parents=True)

    target = resolve_event_directory(tmp_path, 2026, "Trip", DAY)

    assert target == existing


def test_multiple_event_directories_require_a_choice(tmp_path: Path) -> None:
    first = tmp_path / "collection" / "2026" / "2026-01-01_Trip"
    second = tmp_path / "collection" / "2026" / "2026-02-02_Trip"
    first.mkdir(parents=True)
    second.mkdir()

    assert existing_event_directories(tmp_path, 2026, "Trip") == (first, second)
    with pytest.raises(InteractionRequiredError):
        resolve_event_directory(tmp_path, 2026, "Trip", DAY)


def test_ambiguous_event_directory_can_be_chosen(tmp_path: Path) -> None:
    first = tmp_path / "collection" / "2026" / "2026-01-01_Trip"
    second = tmp_path / "collection" / "2026" / "2026-02-02_Trip"
    first.mkdir(parents=True)
    second.mkdir()

    target = resolve_event_directory(tmp_path, 2026, "Trip", DAY, chosen=second)

    assert target == second


def test_event_target_file_aborts(tmp_path: Path) -> None:
    target = tmp_path / "collection" / "2026" / "2026_Misc"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"file")

    with pytest.raises(DestinationConflictError):
        resolve_event_directory(tmp_path, 2026, None, DAY)


def test_final_export_prefers_edit_over_camera() -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    asset_unit = unit(edit, camera)

    assert final_export_candidates(asset_unit) == (edit,)
    assert select_final_export(asset_unit) is edit


def test_standard_media_is_a_final_export_only_when_standalone() -> None:
    standard = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    xmp = source("capture.xmp", AssetRole.XMP)
    assert select_final_export(unit(standard, xmp)) is standard

    with_gcd = unit(standard, source("capture.dng.gcd", AssetRole.GCD, paired=".dng"))
    assert final_export_candidates(with_gcd) == ()


def test_collection_requires_a_final_export() -> None:
    raw = source("capture.ARW", AssetRole.RAW)

    with pytest.raises(MissingFinalExportError):
        select_final_export(unit(raw))


def test_multiple_final_exports_require_a_choice() -> None:
    first = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    second = source("capture.greycard.png", AssetRole.EDIT_EXPORT)
    asset_unit = unit(first, second)

    with pytest.raises(InteractionRequiredError):
        select_final_export(asset_unit)
    assert select_final_export(asset_unit, second) is second

    with pytest.raises(MissingFinalExportError):
        select_final_export(asset_unit, source("other.jpg", AssetRole.EDIT_EXPORT))


def test_xmp_follows_the_final_export() -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    generic = source("capture.xmp", AssetRole.XMP)
    paired_jpg = source("capture.JPG.xmp", AssetRole.XMP, paired=".JPG")
    paired_raw = source("capture.ARW.xmp", AssetRole.XMP, paired=".ARW")
    raw = source("capture.ARW", AssetRole.RAW)
    asset_unit = unit(edit, camera, raw, generic, paired_jpg, paired_raw)

    assert xmp_follows_export(asset_unit, generic, edit)
    assert xmp_follows_export(asset_unit, paired_jpg, edit)
    assert not xmp_follows_export(asset_unit, paired_raw, edit)


def test_master_set_contains_raw_sidecars_and_non_final_media() -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    raw = source("capture.ARW", AssetRole.RAW)
    gcd = source("capture.ARW.gcd", AssetRole.GCD, paired=".ARW")
    raw_xmp = source("capture.ARW.xmp", AssetRole.XMP, paired=".ARW")
    generic_xmp = source("capture.xmp", AssetRole.XMP)
    asset_unit = unit(edit, camera, raw, gcd, raw_xmp, generic_xmp)

    assert master_files(asset_unit, edit) == (camera, raw, raw_xmp, gcd)


def test_camera_final_export_is_not_a_master() -> None:
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    raw = source("capture.ARW", AssetRole.RAW)
    asset_unit = unit(camera, raw)

    assert master_files(asset_unit, camera) == (raw,)


def test_standard_media_collection_has_no_masters() -> None:
    standard = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    xmp = source("capture.xmp", AssetRole.XMP)

    assert master_files(unit(standard, xmp), standard) == ()
