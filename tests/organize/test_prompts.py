from __future__ import annotations

import io
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import pytest

from piclab.organize.errors import InteractionRequiredError, RunCancelledError
from piclab.organize.models import AssetRole, AssetUnit, SourceFile, UnitMetadata
from piclab.organize.planner import (
    DualExportDecision,
    PlanDecisions,
    RawDecision,
    build_plan,
)
from piclab.organize.prompts import (
    Prompter,
    prompt_apply,
    prompt_orphan_deletion,
    resolve_decisions,
)
from piclab.organize.routing import library_day_directory

TIMESTAMP = datetime(2026, 12, 10, 16, 30, 12)
DAY = TIMESTAMP.date()


def source(name: str, role: AssetRole, *, stem: str = "capture") -> SourceFile:
    path = Path("/workspace") / name
    return SourceFile(
        path=path,
        role=role,
        source_stem=stem,
        extension=path.suffix,
    )


def unit(*files: SourceFile, stem: str = "capture") -> AssetUnit:
    return AssetUnit(parent=Path("/workspace"), source_stem=stem, files=files)


def metadata(
    *,
    collection: bool = False,
    album: tuple[str, ...] = (),
    event: tuple[str, ...] = (),
) -> UnitMetadata:
    return UnitMetadata(
        timestamp=TIMESTAMP,
        is_collection=collection,
        album_labels=album,
        event_labels=event,
        item_ids=(1,),
        missing_members=(),
    )


def resolve(
    root: Path,
    units: Mapping[AssetUnit, UnitMetadata | None],
    answer: str,
) -> PlanDecisions:
    return resolve_decisions(
        root=root,
        units=units,
        metadata=units,
        prompter=Prompter(
            interactive=True,
            input_stream=io.StringIO(answer),
            output_stream=io.StringIO(),
        ),
    )


def test_choose_rejects_bad_input_then_accepts(tmp_path: Path) -> None:
    prompter = Prompter(
        interactive=True,
        input_stream=io.StringIO("9\nnope\n2\n"),
        output_stream=io.StringIO(),
    )

    assert prompter.choose("Pick one", ("first", "second")) == 1


def test_non_interactive_choose_reports_options() -> None:
    prompter = Prompter(
        interactive=False,
        input_stream=io.StringIO(),
        output_stream=io.StringIO(),
    )

    with pytest.raises(InteractionRequiredError, match="first"):
        prompter.choose("Pick one", ("first", "second"))


def test_ask_uses_default_and_confirm_defaults_to_no() -> None:
    prompter = Prompter(
        interactive=True,
        input_stream=io.StringIO("\n\n"),
        output_stream=io.StringIO(),
    )

    assert prompter.ask("Label", default="Trip") == "Trip"
    assert not prompter.confirm("Apply?")


def test_multiple_unit_labels_can_choose_or_enter_custom(tmp_path: Path) -> None:
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))
    meta = metadata(album=("Beach", "Trip"))

    chosen = resolve(tmp_path, {asset_unit: meta}, "2\n")
    assert chosen.unit_labels[asset_unit] == "Trip"

    custom = resolve(tmp_path, {asset_unit: meta}, "3\nFamily\n")
    assert custom.unit_labels[asset_unit] == "Family"


def test_raw_move_and_terminate(tmp_path: Path) -> None:
    asset_unit = unit(source("capture.ARW", AssetRole.RAW))

    moved = resolve(tmp_path, {asset_unit: metadata()}, "1\n")
    assert moved.raw_choices[asset_unit] is RawDecision.MOVE

    with pytest.raises(RunCancelledError):
        resolve(tmp_path, {asset_unit: metadata()}, "2\n")


def test_dual_export_choices(tmp_path: Path) -> None:
    edit = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    camera = source("capture.jpg", AssetRole.CAM_EXPORT)
    asset_unit = unit(edit, camera)

    both = resolve(tmp_path, {asset_unit: metadata()}, "1\n")
    assert both.dual_export_choices[asset_unit] is DualExportDecision.BOTH

    edit_only = resolve(tmp_path, {asset_unit: metadata()}, "2\n")
    assert edit_only.dual_export_choices[asset_unit] is DualExportDecision.EDIT_ONLY

    with pytest.raises(RunCancelledError):
        resolve(tmp_path, {asset_unit: metadata()}, "3\n")


def test_multiple_final_exports_requires_a_choice(tmp_path: Path) -> None:
    first = source("capture.greycard.jpg", AssetRole.EDIT_EXPORT)
    second = source("capture.greycard.png", AssetRole.EDIT_EXPORT)
    asset_unit = unit(first, second)

    decisions = resolve(tmp_path, {asset_unit: metadata(collection=True, album=("Trip",))}, "2\n")

    assert decisions.final_exports[asset_unit] is second


def test_day_label_conflict_keeps_existing_label(tmp_path: Path) -> None:
    existing = tmp_path / "library" / "2026" / "12_December" / "10_Old"
    existing.mkdir(parents=True)
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    decisions = resolve(tmp_path, {asset_unit: metadata(album=("Trip",))}, "1\n")

    assert decisions.day_labels[DAY] == "Old"


def test_day_label_conflict_can_choose_incoming_or_custom(tmp_path: Path) -> None:
    existing = tmp_path / "library" / "2026" / "12_December" / "10_Old"
    existing.mkdir(parents=True)
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))

    incoming = resolve(tmp_path, {asset_unit: metadata(album=("Trip",))}, "2\n")
    assert incoming.day_labels[DAY] == "Trip"

    custom = resolve(tmp_path, {asset_unit: metadata(album=("Trip",))}, "4\nFamily\n")
    assert custom.day_labels[DAY] == "Family"


def test_multiple_incoming_day_labels_requires_a_choice(tmp_path: Path) -> None:
    first = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")
    second = unit(source("b.jpg", AssetRole.STANDARD_MEDIA, stem="b"), stem="b")
    units = {
        first: metadata(album=("Trip",)),
        second: metadata(album=("Beach",)),
    }

    decisions = resolve(tmp_path, units, "1\n")

    assert decisions.day_labels[DAY] == "Beach"


def test_single_day_label_is_selected_over_unlabeled_without_prompt(tmp_path: Path) -> None:
    labeled = unit(source("a.jpg", AssetRole.STANDARD_MEDIA, stem="a"), stem="a")
    unlabeled = unit(source("b.jpg", AssetRole.STANDARD_MEDIA, stem="b"), stem="b")
    units = {
        labeled: metadata(album=("Diwali",)),
        unlabeled: metadata(),
    }

    decisions = resolve(tmp_path, units, "")

    plan = build_plan(tmp_path, units, units, decisions)
    assert {planned.library_directory for planned in plan.units} == {
        library_day_directory(tmp_path, DAY, "Diwali")
    }


def test_existing_day_label_is_kept_for_unlabeled_incoming_without_prompt(
    tmp_path: Path,
) -> None:
    existing = library_day_directory(tmp_path, DAY, "Old")
    existing.mkdir(parents=True)
    asset_unit = unit(source("capture.jpg", AssetRole.STANDARD_MEDIA))
    units = {asset_unit: metadata()}

    decisions = resolve(tmp_path, units, "")

    plan = build_plan(tmp_path, units, units, decisions)
    assert plan.units[0].library_directory == existing
    assert plan.directory_renames == ()


def test_event_folder_ambiguity_can_choose_an_existing_folder(tmp_path: Path) -> None:
    first = tmp_path / "collection" / "2026" / "2026-01-01_Trip"
    second = tmp_path / "collection" / "2026" / "2026-02-02_Trip"
    first.mkdir(parents=True)
    second.mkdir()
    asset_unit = unit(source("capture.greycard.jpg", AssetRole.EDIT_EXPORT))

    decisions = resolve(
        tmp_path,
        {asset_unit: metadata(collection=True, album=("Trip",))},
        "2\n",
    )

    assert decisions.event_directories[(2026, "Trip")] == second


def test_orphan_deletion_prompt_returns_the_choice(tmp_path: Path) -> None:
    media = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    gcd = source("capture.jpg.gcd", AssetRole.GCD)
    asset_unit = unit(media, gcd)
    plan = build_plan(
        tmp_path,
        [asset_unit],
        {asset_unit: metadata()},
    )
    assert plan.orphan_sidecars == (gcd,)

    delete = prompter_with("1\n")
    assert prompt_orphan_deletion(plan, delete)

    keep = prompter_with("2\n")
    assert not prompt_orphan_deletion(plan, keep)

    with pytest.raises(InteractionRequiredError):
        prompt_orphan_deletion(plan, Prompter(interactive=False))


def test_orphan_prompt_is_skipped_when_keeping_orphans(tmp_path: Path) -> None:
    media = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    gcd = source("capture.jpg.gcd", AssetRole.GCD)
    asset_unit = unit(media, gcd)
    plan = build_plan(
        tmp_path,
        [asset_unit],
        {asset_unit: metadata()},
        keep_orphans=True,
    )

    assert not prompt_orphan_deletion(plan, Prompter(interactive=False))


def test_apply_confirmation(tmp_path: Path) -> None:
    media = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    asset_unit = unit(media)
    plan = build_plan(tmp_path, [asset_unit], {asset_unit: metadata()})

    assert prompt_apply(plan, prompter_with("1\n"))
    assert not prompt_apply(plan, prompter_with("2\n"))
    with pytest.raises(InteractionRequiredError):
        prompt_apply(plan, Prompter(interactive=False))


def prompter_with(answer: str) -> Prompter:
    return Prompter(
        interactive=True,
        input_stream=io.StringIO(answer),
        output_stream=io.StringIO(),
    )
