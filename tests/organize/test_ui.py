from __future__ import annotations

import io
import json
import unicodedata
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TextIO, cast, override

import pytest

from piclab.organize.executor import ExecutionResult
from piclab.organize.models import AssetRole, AssetUnit, SourceFile, UnitMetadata
from piclab.organize.planner import PlanDecisions, RawDecision, build_plan
from piclab.organize.routing import library_day_directory
from piclab.organize.ui import (
    ColorMode,
    render_error_json,
    render_plan,
    render_plan_json,
    render_result,
    render_result_json,
    resolve_color,
    write_output,
)

TIMESTAMP = datetime(2026, 12, 10, 16, 30, 12)
DAY = TIMESTAMP.date()
STEM = "20261210_163012"


class Tty(io.StringIO):
    """A StringIO that reports itself as a terminal."""

    @override
    def isatty(self) -> bool:
        return True


def load_payload(text: str) -> dict[str, object]:
    return cast("dict[str, object]", json.loads(text))


def source(
    root: Path,
    name: str,
    role: AssetRole,
    *,
    stem: str = "capture",
    paired: str | None = None,
) -> SourceFile:
    path = root / name
    return SourceFile(
        path=path,
        role=role,
        source_stem=stem,
        extension=path.suffix,
        paired_extension=paired,
    )


def unit(root: Path, *files: SourceFile, stem: str = "capture") -> AssetUnit:
    return AssetUnit(parent=root, source_stem=stem, files=files)


def metadata(
    *,
    timestamp: datetime = TIMESTAMP,
    collection: bool = False,
    album: tuple[str, ...] = ("Trip",),
) -> UnitMetadata:
    return UnitMetadata(
        timestamp=timestamp,
        is_collection=collection,
        album_labels=album,
        event_labels=(),
        item_ids=(1,),
        missing_members=(),
    )


def plan_for(
    root: Path,
    units: dict[AssetUnit, UnitMetadata | None],
    decisions: PlanDecisions | None = None,
    *,
    keep_orphans: bool = False,
    unknown_files: tuple[Path, ...] = (),
):
    return build_plan(
        root,
        list(units),
        units,
        decisions,
        keep_orphans=keep_orphans,
        unknown_files=unknown_files,
    )


def make_plan(root: Path):
    media = source(root, "capture.jpg", AssetRole.STANDARD_MEDIA)
    asset_unit = unit(root, media)
    return plan_for(root, {asset_unit: metadata()})


def display_width(text: str) -> int:
    width = 0
    for character in text:
        if unicodedata.combining(character):
            continue
        width += 2 if unicodedata.east_asian_width(character) in {"W", "F"} else 1
    return width


def section_lines(text: str, header: str) -> list[str]:
    lines = text.splitlines()
    try:
        start = lines.index(f"[{header}]")
    except ValueError:
        return []
    collected: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("[") and line.endswith("]"):
            break
        collected.append(line)
    return collected


def test_color_mode_resolution() -> None:
    terminal = Tty()

    assert resolve_color(ColorMode.AUTO, terminal, {})
    assert not resolve_color(ColorMode.AUTO, terminal, {"NO_COLOR": ""})
    assert resolve_color(ColorMode.ALWAYS, terminal, {"NO_COLOR": ""})
    assert not resolve_color(ColorMode.NEVER, terminal, {})
    assert not resolve_color(ColorMode.AUTO, io.StringIO(), {})


def test_write_output_skips_pager_for_a_non_terminal() -> None:
    stream = io.StringIO()

    write_output("hello\n", stream=stream, env={"PAGER": "cat"})

    assert stream.getvalue() == "hello\n"


def test_write_output_uses_the_configured_pager(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = Tty()
    calls: list[tuple[list[str], str]] = []

    def fake_run(
        command: Sequence[str],
        *,
        input: str,
        text: bool,
        stdout: TextIO,
        check: bool,
    ) -> SimpleNamespace:
        calls.append((list(command), input))
        assert text
        assert stdout is stream
        assert check is False
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("subprocess.run", fake_run)

    write_output("hello\n", stream=stream, env={"PAGER": "cat -n"})

    assert calls == [(["cat", "-n"], "hello\n")]
    assert stream.getvalue() == ""


@pytest.mark.parametrize(
    ("pager", "expected"),
    [
        ("less", ["less", "--mouse"]),
        ("less -FRX", ["less", "-FRX", "--mouse"]),
        ("/usr/bin/less -FRX", ["/usr/bin/less", "-FRX", "--mouse"]),
        ("less -FRX --mouse", ["less", "-FRX", "--mouse"]),
        ("less -FRX --no-mouse", ["less", "-FRX", "--no-mouse"]),
    ],
)
def test_write_output_enables_mouse_scrolling_for_less(
    monkeypatch: pytest.MonkeyPatch,
    pager: str,
    expected: list[str],
) -> None:
    stream = Tty()
    calls: list[list[str]] = []

    def fake_run(
        command: Sequence[str],
        *,
        input: str,
        text: bool,
        stdout: TextIO,
        check: bool,
    ) -> SimpleNamespace:
        calls.append(list(command))
        assert stdout is stream
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("subprocess.run", fake_run)
    environment = {"PAGER": pager}

    write_output("hello\n", stream=stream, env=environment)

    assert calls == [expected]
    assert environment == {"PAGER": pager}


def test_write_output_does_not_enable_mouse_for_other_pagers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = Tty()
    calls: list[list[str]] = []

    def fake_run(
        command: Sequence[str],
        *,
        input: str,
        text: bool,
        stdout: TextIO,
        check: bool,
    ) -> SimpleNamespace:
        calls.append(list(command))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("subprocess.run", fake_run)

    write_output("hello\n", stream=stream, env={"PAGER": "more -f"})

    assert calls == [["more", "-f"]]


def test_write_output_falls_back_when_the_pager_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = Tty()

    def fake_run(*args: object, **kwargs: object) -> None:
        raise OSError("missing pager")

    monkeypatch.setattr("subprocess.run", fake_run)

    write_output("hello\n", stream=stream, env={"PAGER": "missing"})

    assert stream.getvalue() == "hello\n"


def test_summary_and_details_rendering(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)

    summary = render_plan(plan)
    details = render_plan(plan, details=True)

    assert "piclab organize plan" in summary
    assert str(plan.root) in summary
    assert "Units: 1 (0 collection, 1 library)" in summary
    assert "Files to place: 1 (1 JPG)" in summary
    assert "Left in place by decision: 0" in summary
    assert "Orphan sidecars (to be deleted): 0" in summary
    assert "Unknown files: 0" in summary
    assert "Actions:" not in summary
    assert "Library folder renames" not in summary
    assert section_lines(summary, "library") == ["2026/12_December/10_Trip  [1 unit, 1 file]"]

    assert "capture.jpg" not in summary
    assert f"capture.jpg  -> {STEM}.jpg" in details
    assert "move" not in details


def test_summary_separates_orphan_units(tmp_path: Path) -> None:
    sidecar = source(tmp_path, "capture.xmp", AssetRole.XMP)
    asset_unit = unit(tmp_path, sidecar)
    plan = plan_for(tmp_path, {asset_unit: None})

    text = render_plan(plan)
    payload = load_payload(render_plan_json(plan))
    summary = cast("dict[str, object]", payload["summary"])

    assert "Units: 0 (0 collection, 0 library)" in text
    assert "Left in place by decision: 0" in text
    assert "Orphan sidecars (to be deleted): 1" in text
    assert "capture.xmp  [Orphan: to be deleted]" in text
    assert "[library]" not in text
    assert summary["library_units"] == 0
    assert summary["orphan_units"] == 1


def test_files_to_place_counts_unique_sources_and_literal_extensions(
    tmp_path: Path,
) -> None:
    first = unit(
        tmp_path,
        source(tmp_path, "one.jpg", AssetRole.STANDARD_MEDIA, stem="one"),
        source(tmp_path, "one.xmp", AssetRole.XMP, stem="one"),
        stem="one",
    )
    second = unit(
        tmp_path,
        source(tmp_path, "two.JPG", AssetRole.STANDARD_MEDIA, stem="two"),
        stem="two",
    )
    plan = plan_for(tmp_path, {first: metadata(), second: metadata()})

    text = render_plan(plan)

    assert "Units: 2 (0 collection, 2 library)" in text
    assert "Files to place: 3 (2 JPG, 1 XMP)" in text


def test_library_details_keep_units_compact(tmp_path: Path) -> None:
    first = source(tmp_path, "one.jpg", AssetRole.STANDARD_MEDIA, stem="one")
    second = source(tmp_path, "two.jpg", AssetRole.STANDARD_MEDIA, stem="two")
    first_unit = unit(tmp_path, first, stem="one")
    second_unit = unit(tmp_path, second, stem="two")
    plan = plan_for(
        tmp_path,
        {
            first_unit: metadata(timestamp=TIMESTAMP),
            second_unit: metadata(timestamp=TIMESTAMP),
        },
    )

    section = section_lines(render_plan(plan, details=True), "library")

    detail_lines = [line for line in section if line.startswith("    ")]
    assert detail_lines == [
        f"    one.jpg  -> {STEM}_001.jpg",
        f"    two.jpg  -> {STEM}_002.jpg",
    ]
    assert all(section[:-1])


def test_collection_details_separate_units(tmp_path: Path) -> None:
    first = source(tmp_path, "one.jpg", AssetRole.STANDARD_MEDIA, stem="one")
    second = source(tmp_path, "two.jpg", AssetRole.STANDARD_MEDIA, stem="two")
    first_unit = unit(tmp_path, first, stem="one")
    second_unit = unit(tmp_path, second, stem="two")
    plan = plan_for(
        tmp_path,
        {
            first_unit: metadata(collection=True),
            second_unit: metadata(collection=True),
        },
    )

    section = section_lines(render_plan(plan, details=True), "collection")

    assert "" in section
    assert section.index("") < len(section) - 1


def test_leftovers_are_plain_except_for_status(tmp_path: Path) -> None:
    sidecar = source(tmp_path, "capture.xmp", AssetRole.XMP)
    asset_unit = unit(tmp_path, sidecar)
    plan = plan_for(tmp_path, {asset_unit: None})

    text = render_plan(plan, color=True)
    lines = text.splitlines()

    assert "[leftovers]" in lines
    leftover = next(line for line in lines if "capture.xmp" in line)
    assert "\x1b[33mcapture.xmp" not in leftover
    assert "\x1b[34mcapture.xmp" not in leftover
    assert "\x1b[31m[Orphan: to be deleted]" in leftover


def test_collection_groups_masters_and_exports(tmp_path: Path) -> None:
    export = source(
        tmp_path,
        "capture.greycard.jpg",
        AssetRole.EDIT_EXPORT,
    )
    raw = source(tmp_path, "capture.raf", AssetRole.RAW)
    xmp = source(tmp_path, "capture.raf.xmp", AssetRole.XMP, paired=".raf")
    gcd = source(tmp_path, "capture.raf.gcd", AssetRole.GCD, paired=".raf")
    asset_unit = unit(tmp_path, export, raw, xmp, gcd)
    plan = plan_for(
        tmp_path,
        {asset_unit: metadata(collection=True)},
    )

    text = render_plan(plan, details=True)

    assert "Units: 1 (1 collection, 0 library)" in text
    assert "Files to place: 4 (1 GCD, 1 JPG, 1 RAF, 1 XMP)" in text
    assert section_lines(text, "collection")[0].endswith("[1 unit, 3 masters, 1 export]")
    collection = "\n".join(section_lines(text, "collection"))
    assert "masters/" in collection
    assert "exports/" in collection
    assert "capture.greycard.jpg" in collection
    assert "-> exports/" in collection
    assert "capture.raf" in collection
    assert "-> masters/" in collection


def test_collection_without_masters_omits_the_masters_component(
    tmp_path: Path,
) -> None:
    media = source(tmp_path, "capture.jpg", AssetRole.STANDARD_MEDIA)
    asset_unit = unit(tmp_path, media)
    plan = plan_for(tmp_path, {asset_unit: metadata(collection=True)})

    text = render_plan(plan)

    assert section_lines(text, "collection") == ["2026/2026-12-10_Trip  [1 unit, 1 export]"]


def test_collection_final_export_appears_in_both_detail_sections(
    tmp_path: Path,
) -> None:
    media = source(tmp_path, "capture.jpg", AssetRole.STANDARD_MEDIA)
    asset_unit = unit(tmp_path, media)
    plan = plan_for(tmp_path, {asset_unit: metadata(collection=True)})

    text = render_plan(plan, details=True)

    assert "Files to place: 1 (1 JPG)" in text
    library = "\n".join(section_lines(text, "library"))
    collection = "\n".join(section_lines(text, "collection"))
    assert f"capture.jpg  -> {STEM}.jpg" in library
    assert f"capture.jpg  -> exports/{STEM}.jpg" in collection
    assert text.count("capture.jpg") == 2


def test_leftovers_render_mixed_statuses_in_one_section(tmp_path: Path) -> None:
    raw = source(tmp_path, "raw.raf", AssetRole.RAW, stem="raw")
    camera = source(tmp_path, "raw.jpg", AssetRole.CAM_EXPORT, stem="raw")
    sidecar = source(tmp_path, "raw.xmp", AssetRole.XMP, stem="raw")
    routed = unit(tmp_path, raw, camera, sidecar, stem="raw")

    orphan = source(tmp_path, "orphan.raf.gcd", AssetRole.GCD, paired=".raf")
    orphan_unit = unit(tmp_path, orphan, stem="orphan")
    unknown = tmp_path / "notes" / "readme.txt"
    plan = plan_for(
        tmp_path,
        {routed: metadata(), orphan_unit: None},
        PlanDecisions(raw_choices={routed: RawDecision.MOVE}),
        unknown_files=(unknown,),
    )

    text = render_plan(plan)

    assert "Units: 1 (0 collection, 1 library)" in text
    assert "Files to place: 1 (1 RAF)" in text
    assert "Left in place by decision: 2" in text
    assert "Orphan sidecars (to be deleted): 1" in text
    assert "Unknown files: 1" in text
    assert text.count("[leftovers]") == 1
    leftovers = section_lines(text, "leftovers")
    statuses = [line.rsplit("  [", 1)[1] for line in leftovers]
    assert statuses == [
        "Left in place]",
        "Left in place]",
        "Orphan: to be deleted]",
        "Unknown: left in place]",
    ]
    assert [line.split("  [")[0].strip() for line in leftovers] == [
        "raw.jpg",
        "raw.xmp",
        "orphan.raf.gcd",
        "notes/readme.txt",
    ]


def test_keep_orphans_changes_only_the_orphan_state(tmp_path: Path) -> None:
    sidecar = source(tmp_path, "capture.xmp", AssetRole.XMP)
    asset_unit = unit(tmp_path, sidecar)
    plan = plan_for(tmp_path, {asset_unit: None}, keep_orphans=True)

    text = render_plan(plan)

    assert "Orphan sidecars (left in place): 1" in text
    assert "capture.xmp  [Orphan: left in place]" in text
    assert "to be deleted" not in text


def test_renames_render_with_and_without_details(tmp_path: Path) -> None:
    existing = library_day_directory(tmp_path, DAY, "Old")
    existing.mkdir(parents=True)
    media = source(tmp_path, "capture.jpg", AssetRole.STANDARD_MEDIA)
    asset_unit = unit(tmp_path, media)
    plan = plan_for(
        tmp_path,
        {asset_unit: metadata()},
        PlanDecisions(day_labels={DAY: "New"}),
    )

    for details in (False, True):
        text = render_plan(plan, details=details)
        assert "Library folder renames: 1" in text
        assert [line for line in section_lines(text, "library folder renames") if line] == [
            "2026/12_December/10_Old  -> 2026/12_December/10_New"
        ]

    assert "Library folder renames" not in render_plan(make_plan(tmp_path / "fresh"))


def test_library_stats_columns_are_aligned(tmp_path: Path) -> None:
    first = source(tmp_path, "one.jpg", AssetRole.STANDARD_MEDIA, stem="one")
    second = source(tmp_path, "two.jpg", AssetRole.STANDARD_MEDIA, stem="two")
    first_unit = unit(tmp_path, first, stem="one")
    second_unit = unit(tmp_path, second, stem="two")
    plan = plan_for(
        tmp_path,
        {
            first_unit: metadata(
                timestamp=datetime(2026, 12, 10, 16, 30, 12),
                album=("A",),
            ),
            second_unit: metadata(
                timestamp=datetime(2026, 12, 11, 16, 30, 12),
                album=("Longer-Name",),
            ),
        },
    )

    text = render_plan(plan)
    section = section_lines(text, "library")
    group_lines = [line for line in section if line]

    assert len(group_lines) == 2
    assert group_lines[0].index("[") == group_lines[1].index("[")
    assert all(section[:-1])


def test_long_paths_keep_two_spaces_before_the_suffix(tmp_path: Path) -> None:
    label = "x" * 80
    media = source(tmp_path, "capture.jpg", AssetRole.STANDARD_MEDIA)
    asset_unit = unit(tmp_path, media)
    plan = plan_for(tmp_path, {asset_unit: metadata(album=(label,))})

    line = section_lines(render_plan(plan), "library")[0]

    assert "  [1 unit, 1 file]" in line


def test_wide_characters_are_padded_by_display_width(tmp_path: Path) -> None:
    narrow = source(tmp_path, "one.jpg", AssetRole.STANDARD_MEDIA, stem="one")
    wide = source(tmp_path, "two.jpg", AssetRole.STANDARD_MEDIA, stem="two")
    narrow_unit = unit(tmp_path, narrow, stem="one")
    wide_unit = unit(tmp_path, wide, stem="two")
    plan = plan_for(
        tmp_path,
        {
            narrow_unit: metadata(
                timestamp=datetime(2026, 12, 10, 16, 30, 12),
                album=("abcdefg",),
            ),
            wide_unit: metadata(
                timestamp=datetime(2026, 12, 11, 16, 30, 12),
                album=("日本語",),
            ),
        },
    )

    lines = [line for line in section_lines(render_plan(plan), "library") if line]

    assert len(lines) == 2
    columns = [display_width(line[: line.index("[")]) for line in lines]
    assert columns[0] == columns[1]


def test_empty_plan_renders_only_the_summary(tmp_path: Path) -> None:
    plan = build_plan(tmp_path, [], {})

    text = render_plan(plan)

    assert "Units: 0 (0 collection, 0 library)" in text
    assert "Files to place: 0" in text
    assert "[library]" not in text
    assert "[collection]" not in text
    assert "[leftovers]" not in text
    assert text.endswith("\n")


def test_color_rendering(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)

    plain = render_plan(plan, color=False)
    colored = render_plan(plan, color=True)

    assert "\x1b[" not in plain
    assert "\x1b[" in colored
    assert colored.replace("\x1b[0m", "").replace("\x1b[1m", "").replace("\x1b[34m", "") == plain


def test_plan_json_contract(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)

    payload = load_payload(render_plan_json(plan))
    summary = cast("dict[str, object]", payload["summary"])
    units = cast("list[object]", payload["units"])
    unit_payload = cast("dict[str, object]", units[0])
    actions = cast("list[object]", unit_payload["actions"])
    action = cast("dict[str, object]", actions[0])

    assert payload["status"] == "planned"
    assert payload["root"] == str(plan.root)
    assert summary == {
        "actions": 1,
        "collections": 0,
        "copies": 0,
        "directory_renames": 0,
        "left_in_place": 0,
        "library_units": 1,
        "moves": 1,
        "orphan_sidecars": 0,
        "orphan_units": 0,
        "units": 1,
        "unknown_files": 0,
    }
    assert action["kind"] == "move"
    assert unit_payload["timestamp"] == TIMESTAMP.isoformat()


def test_result_rendering() -> None:
    result = ExecutionResult(
        copied=1,
        moved=2,
        deleted_orphans=3,
        removed_directories=(Path("/workspace/incoming"),),
        remaining_directories=(),
    )

    text = render_result(result)
    payload = load_payload(render_result_json(result))

    assert "2 moved, 1 copied, 3 orphan sidecar(s) deleted" in text
    assert payload["status"] == "applied"
    assert payload["copied"] == 1
    assert payload["moved"] == 2
    assert payload["deleted_orphans"] == 3


def test_error_json_contract() -> None:
    payload = load_payload(render_error_json("no plan", 2, status="conflict"))

    assert payload == {
        "status": "conflict",
        "exit_code": 2,
        "error": "no plan",
    }
