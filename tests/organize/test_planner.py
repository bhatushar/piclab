from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import pytest

from piclab.organize.errors import (
    DestinationConflictError,
    InteractionRequiredError,
    MissingFinalExportError,
)
from piclab.organize.models import AssetRole, AssetUnit, SourceFile, UnitMetadata
from piclab.organize.planner import (
    ActionKind,
    DualExportDecision,
    OrganizePlan,
    PlanAction,
    PlanDecisions,
    RawDecision,
    build_plan,
)
from piclab.organize.routing import library_day_directory

TIMESTAMP = datetime(2026, 12, 10, 16, 30, 12)
STEM = "20261210_163012"
DAY = TIMESTAMP.date()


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


def metadata(
    *,
    timestamp: datetime = TIMESTAMP,
    collection: bool = False,
    album: tuple[str, ...] = (),
    event: tuple[str, ...] = (),
) -> UnitMetadata:
    return UnitMetadata(
        timestamp=timestamp,
        is_collection=collection,
        album_labels=album,
        event_labels=event,
        item_ids=(1,),
        missing_members=(),
    )


def plan_for(
    root: Path,
    units: Mapping[AssetUnit, UnitMetadata | None],
    decisions: PlanDecisions | None = None,
    *,
    keep_orphans: bool = False,
) -> OrganizePlan:
    return build_plan(
        root,
        list(units),
        units,
        decisions,
        keep_orphans=keep_orphans,
    )


def actions_for(plan: OrganizePlan, name: str) -> list[PlanAction]:
    return [action for action in plan.actions if action.source.name == name]


def day_folder(root: Path, label: str | None = None) -> Path:
    return library_day_directory(root, DAY, label)


def test_non_collection_standard_media_and_xmp_move_to_library(tmp_path: Path) -> None:
    media = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    xmp = source("capture.xmp", AssetRole.XMP)
    asset_unit = unit(media, xmp)

    plan = plan_for(tmp_path, {asset_unit: metadata()})

    assert plan.actions == (
        PlanAction(asset_unit, media, day_folder(tmp_path) / f"{STEM}.jpg", ActionKind.MOVE),
        PlanAction(asset_unit, xmp, day_folder(tmp_path) / f"{STEM}.xmp", ActionKind.MOVE),
    )
    assert plan.left_in_place == ()
    assert plan.orphan_sidecars == ()


def test_non_collection_paired_xmp_keeps_extension_specific_name(tmp_path: Path) -> None:
    media = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    xmp = source("capture.JPG.xmp", AssetRole.XMP, paired=".JPG")
    asset_unit = unit(media, xmp)

    plan = plan_for(tmp_path, {asset_unit: metadata()})

    assert [action.destination.name for action in actions_for(plan, "capture.JPG.xmp")] == [
        f"{STEM}.jpg.xmp"
    ]


def test_dual_export_requires_a_decision(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    asset_unit = unit(edit, camera)

    with pytest.raises(InteractionRequiredError, match="both edit and camera"):
        plan_for(tmp_path, {asset_unit: metadata()})


def test_dual_export_both_moves_edit_and_camera(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    asset_unit = unit(edit, camera)
    decisions = PlanDecisions(dual_export_choices={asset_unit: DualExportDecision.BOTH})

    plan = plan_for(tmp_path, {asset_unit: metadata()}, decisions)

    assert actions_for(plan, "capture.greycard.jpg")[0].destination.name == f"{STEM}.jpg"
    assert actions_for(plan, "capture.jpg")[0].destination.name == f"{STEM}.cam.jpg"


def test_dual_export_edit_only_leaves_camera(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    asset_unit = unit(edit, camera)
    decisions = PlanDecisions(dual_export_choices={asset_unit: DualExportDecision.EDIT_ONLY})

    plan = plan_for(tmp_path, {asset_unit: metadata()}, decisions)

    assert [action.source for action in plan.actions] == [edit]
    assert [item.name for item in plan.left_in_place] == ["capture.jpg"]


def test_dual_export_terminate_leaves_everything(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    asset_unit = unit(edit, camera)
    decisions = PlanDecisions(dual_export_choices={asset_unit: DualExportDecision.TERMINATE})

    plan = plan_for(tmp_path, {asset_unit: metadata()}, decisions)

    assert plan.actions == ()
    assert plan.units[0].terminated
    assert {item.name for item in plan.left_in_place} == {
        "capture.greycard.jpg",
        "capture.jpg",
    }


def test_non_collection_raw_requires_a_decision(tmp_path: Path) -> None:
    raw = source("capture.ARW", AssetRole.RAW)
    asset_unit = unit(raw)

    with pytest.raises(InteractionRequiredError, match="raw files"):
        plan_for(tmp_path, {asset_unit: metadata()})


def test_raw_move_routes_raw_and_paired_xmp_and_orphans_gcd(tmp_path: Path) -> None:
    raw = source("capture.ARW", AssetRole.RAW)
    xmp = source("capture.ARW.xmp", AssetRole.XMP, paired=".ARW")
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    gcd = source("capture.ARW.gcd", AssetRole.GCD, paired=".ARW")
    asset_unit = unit(raw, xmp, camera, gcd)
    decisions = PlanDecisions(raw_choices={asset_unit: RawDecision.MOVE})

    plan = plan_for(tmp_path, {asset_unit: metadata()}, decisions)

    assert {action.source.name for action in plan.actions} == {
        "capture.ARW",
        "capture.ARW.xmp",
    }
    assert {action.destination.name for action in plan.actions} == {
        f"{STEM}.ARW",
        f"{STEM}.ARW.xmp",
    }
    assert {item.name for item in plan.left_in_place} == {"capture.jpg", "capture.ARW.gcd"}
    assert [item.name for item in plan.orphan_sidecars] == ["capture.ARW.gcd"]


def test_raw_terminate_leaves_everything_without_orphans(tmp_path: Path) -> None:
    raw = source("capture.ARW", AssetRole.RAW)
    gcd = source("capture.ARW.gcd", AssetRole.GCD, paired=".ARW")
    asset_unit = unit(raw, gcd)
    decisions = PlanDecisions(raw_choices={asset_unit: RawDecision.TERMINATE})

    plan = plan_for(tmp_path, {asset_unit: metadata()}, decisions)

    assert plan.actions == ()
    assert plan.orphan_sidecars == ()
    assert {item.name for item in plan.left_in_place} == {"capture.ARW", "capture.ARW.gcd"}


def test_generic_xmp_stays_when_another_media_remains(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    xmp = source("capture.xmp", AssetRole.XMP)
    asset_unit = unit(edit, camera, xmp)
    decisions = PlanDecisions(dual_export_choices={asset_unit: DualExportDecision.EDIT_ONLY})

    plan = plan_for(tmp_path, {asset_unit: metadata()}, decisions)

    assert [action.source for action in plan.actions] == [edit]
    assert [item.name for item in plan.left_in_place] == ["capture.jpg", "capture.xmp"]
    assert plan.orphan_sidecars == ()


def test_orphan_unit_is_listed_for_deletion(tmp_path: Path) -> None:
    xmp = source("lost.xmp", AssetRole.XMP)
    gcd = source("lost.dng.gcd", AssetRole.GCD, paired=".dng")
    asset_unit = unit(xmp, gcd, stem="lost")

    plan = plan_for(tmp_path, {asset_unit: None})

    assert plan.actions == ()
    assert {item.name for item in plan.orphan_sidecars} == {"lost.xmp", "lost.dng.gcd"}


def test_keep_orphans_is_recorded_on_the_plan(tmp_path: Path) -> None:
    xmp = source("lost.xmp", AssetRole.XMP)
    asset_unit = unit(xmp, stem="lost")

    plan = plan_for(tmp_path, {asset_unit: None}, keep_orphans=True)

    assert plan.keep_orphans
    assert plan.orphan_sidecars == (xmp,)


def test_collection_routes_export_to_library_and_exports(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    asset_unit = unit(edit)
    meta = metadata(collection=True, album=("Trip",))

    plan = plan_for(tmp_path, {asset_unit: meta})
    library = day_folder(tmp_path, "Trip")
    exports = tmp_path / "collection" / "2026" / "2026-12-10_Trip" / "exports"

    assert plan.units[0].library_directory == library
    assert plan.units[0].event_directory == exports.parent
    assert actions_for(plan, "capture.greycard.jpg") == [
        PlanAction(asset_unit, edit, exports / f"{STEM}.jpg", ActionKind.MOVE),
        PlanAction(asset_unit, edit, library / f"{STEM}.jpg", ActionKind.COPY),
    ]


def test_collection_masters_include_raw_camera_and_raw_xmp(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    raw = source("capture.ARW", AssetRole.RAW)
    gcd = source("capture.ARW.gcd", AssetRole.GCD, paired=".ARW")
    raw_xmp = source("capture.ARW.xmp", AssetRole.XMP, paired=".ARW")
    asset_unit = unit(edit, camera, raw, gcd, raw_xmp)
    meta = metadata(collection=True, album=("Trip",))

    plan = plan_for(tmp_path, {asset_unit: meta})
    masters = tmp_path / "collection" / "2026" / "2026-12-10_Trip" / "masters"

    assert {
        action.source.name for action in plan.actions if action.destination.parent == masters
    } == {
        "capture.jpg",
        "capture.ARW",
        "capture.ARW.gcd",
        "capture.ARW.xmp",
    }
    assert all(
        action.kind is ActionKind.MOVE
        for action in plan.actions
        if action.destination.parent == masters
    )


def test_collection_jpeg_xmp_is_copied_to_library_and_moved_to_exports(
    tmp_path: Path,
) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    xmp = source("capture.JPG.xmp", AssetRole.XMP, paired=".JPG")
    asset_unit = unit(edit, xmp)
    meta = metadata(collection=True, album=("Trip",))

    plan = plan_for(tmp_path, {asset_unit: meta})
    library = day_folder(tmp_path, "Trip")
    exports = tmp_path / "collection" / "2026" / "2026-12-10_Trip" / "exports"

    assert actions_for(plan, "capture.JPG.xmp") == [
        PlanAction(asset_unit, xmp, exports / f"{STEM}.jpg.xmp", ActionKind.MOVE),
        PlanAction(asset_unit, xmp, library / f"{STEM}.jpg.xmp", ActionKind.COPY),
    ]


def test_standard_media_collection_has_no_masters(tmp_path: Path) -> None:
    media = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    xmp = source("capture.xmp", AssetRole.XMP)
    asset_unit = unit(media, xmp)
    meta = metadata(collection=True, album=("Trip",))

    plan = plan_for(tmp_path, {asset_unit: meta})

    assert plan.actions
    assert not any("masters" in action.destination.parts for action in plan.actions)
    assert {action.kind for action in plan.actions} == {ActionKind.COPY, ActionKind.MOVE}


def test_collection_without_final_export_aborts(tmp_path: Path) -> None:
    raw = source("capture.ARW", AssetRole.RAW)
    asset_unit = unit(raw)

    with pytest.raises(MissingFinalExportError):
        plan_for(tmp_path, {asset_unit: metadata(collection=True)})


def test_collection_ambiguous_final_export_requires_a_choice(tmp_path: Path) -> None:
    first = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    second = source("capture.greycard.png", AssetRole.EDIT_EXPORT)
    asset_unit = unit(first, second)
    meta = metadata(collection=True, album=("Trip",))

    with pytest.raises(InteractionRequiredError, match="Multiple final exports"):
        plan_for(tmp_path, {asset_unit: meta})

    plan = plan_for(
        tmp_path,
        {asset_unit: meta},
        PlanDecisions(final_exports={asset_unit: second}),
    )
    assert {action.kind for action in actions_for(plan, "capture.greycard.png")} == {
        ActionKind.COPY,
        ActionKind.MOVE,
    }
    assert [action.kind for action in actions_for(plan, "capture.greycard.jpg")] == [
        ActionKind.MOVE
    ]


def test_same_day_label_conflict_requires_a_decision(tmp_path: Path) -> None:
    first = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")
    second = unit(source("b.jpg", AssetRole.STANDARD_MEDIA, stem="b"), stem="b")
    units = {
        first: metadata(album=("Trip",)),
        second: metadata(album=("Beach",)),
    }

    with pytest.raises(InteractionRequiredError, match="labels disagree"):
        plan_for(tmp_path, units)


def test_single_day_label_is_selected_over_unlabeled_without_a_decision(tmp_path: Path) -> None:
    labeled = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")
    unlabeled = unit(source("b.jpg", AssetRole.STANDARD_MEDIA, stem="b"), stem="b")
    units = {
        labeled: metadata(album=("Diwali",)),
        unlabeled: metadata(),
    }

    plan = plan_for(tmp_path, units)

    assert {planned.library_directory for planned in plan.units} == {day_folder(tmp_path, "Diwali")}


def test_existing_day_label_is_reused_for_unlabeled_incoming(tmp_path: Path) -> None:
    existing = day_folder(tmp_path, "Old")
    existing.mkdir(parents=True)
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    plan = plan_for(tmp_path, {asset_unit: metadata()})

    assert plan.units[0].library_directory == existing
    assert plan.directory_renames == ()


def test_unlabeled_existing_day_folder_is_renamed_for_a_single_incoming_label(
    tmp_path: Path,
) -> None:
    existing = day_folder(tmp_path, None)
    existing.mkdir(parents=True)
    labeled = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")
    unlabeled = unit(source("b.jpg", AssetRole.STANDARD_MEDIA, stem="b"), stem="b")
    units = {
        labeled: metadata(album=("Diwali",)),
        unlabeled: metadata(),
    }

    plan = plan_for(tmp_path, units)

    assert {planned.library_directory for planned in plan.units} == {day_folder(tmp_path, "Diwali")}
    assert [(rename.source, rename.destination) for rename in plan.directory_renames] == [
        (existing, day_folder(tmp_path, "Diwali"))
    ]


def test_day_decision_merges_same_day_units(tmp_path: Path) -> None:
    first = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")
    second = unit(source("b.jpg", AssetRole.STANDARD_MEDIA, stem="b"), stem="b")
    units = {
        first: metadata(album=("Trip",)),
        second: metadata(album=("Beach",)),
    }
    decisions = PlanDecisions(day_labels={DAY: "Together"})

    plan = plan_for(tmp_path, units, decisions)
    folder = day_folder(tmp_path, "Together")

    assert {planned.library_directory for planned in plan.units} == {folder}


def test_existing_day_folder_is_reused(tmp_path: Path) -> None:
    existing = day_folder(tmp_path, "Old")
    existing.mkdir(parents=True)
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    plan = plan_for(tmp_path, {asset_unit: metadata(album=("Old",))})

    assert plan.units[0].library_directory == existing
    assert plan.directory_renames == ()


def test_day_label_change_plans_a_rename(tmp_path: Path) -> None:
    existing = day_folder(tmp_path, "Old")
    existing.mkdir(parents=True)
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))
    decisions = PlanDecisions(day_labels={DAY: "New"})

    plan = plan_for(tmp_path, {asset_unit: metadata(album=("Trip",))}, decisions)

    assert plan.units[0].library_directory == day_folder(tmp_path, "New")
    assert [(rename.source, rename.destination) for rename in plan.directory_renames] == [
        (existing, day_folder(tmp_path, "New"))
    ]


def test_multiple_existing_day_folders_abort(tmp_path: Path) -> None:
    month = day_folder(tmp_path).parent
    (month / "10_One").mkdir(parents=True)
    (month / "10_Two").mkdir()
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    with pytest.raises(DestinationConflictError):
        plan_for(tmp_path, {asset_unit: metadata()})


def test_event_directory_ambiguity_requires_a_choice(tmp_path: Path) -> None:
    first = tmp_path / "collection" / "2026" / "2026-01-01_Trip"
    second = tmp_path / "collection" / "2026" / "2026-02-02_Trip"
    first.mkdir(parents=True)
    second.mkdir()
    asset_unit = unit(source("capture.greycard.jpg", AssetRole.EDIT_EXPORT))
    meta = metadata(collection=True, album=("Trip",))

    with pytest.raises(InteractionRequiredError, match="Multiple event folders"):
        plan_for(tmp_path, {asset_unit: meta})

    plan = plan_for(
        tmp_path,
        {asset_unit: meta},
        PlanDecisions(event_directories={(2026, "Trip"): second}),
    )
    assert plan.units[0].event_directory == second


def test_sequence_allocation_is_shared_and_ordered(tmp_path: Path) -> None:
    first = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")
    second = unit(source("b.jpg", AssetRole.STANDARD_MEDIA, stem="b"), stem="b")
    units = {
        second: metadata(),
        first: metadata(),
    }

    plan = plan_for(tmp_path, units)

    assert [planned.unit.source_stem for planned in plan.units] == ["a", "b"]
    assert [action.destination.name for action in plan.actions] == [
        f"{STEM}_001.jpg",
        f"{STEM}_002.jpg",
    ]


def test_plan_reports_unknown_files_and_leftovers(tmp_path: Path) -> None:
    media = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    asset_unit = unit(media)
    unknown = tmp_path / "notes.txt"

    plan = build_plan(tmp_path, [asset_unit], {asset_unit: metadata()}, unknown_files=[unknown])

    assert plan.unknown_files == (unknown,)
    assert plan.left_in_place == ()
