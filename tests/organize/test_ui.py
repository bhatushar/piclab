from __future__ import annotations

import io
import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TextIO, cast, override

import pytest

from piclab.organize.executor import ExecutionResult
from piclab.organize.models import AssetRole, AssetUnit, SourceFile, UnitMetadata
from piclab.organize.planner import build_plan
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


class Tty(io.StringIO):
    """A StringIO that reports itself as a terminal."""

    @override
    def isatty(self) -> bool:
        return True


def load_payload(text: str) -> dict[str, object]:
    return cast("dict[str, object]", json.loads(text))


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


def metadata() -> UnitMetadata:
    return UnitMetadata(
        timestamp=TIMESTAMP,
        is_collection=False,
        album_labels=("Trip",),
        event_labels=(),
        item_ids=(1,),
        missing_members=(),
    )


def make_plan(tmp_path: Path):
    media = source("capture.jpg", AssetRole.STANDARD_MEDIA)
    asset_unit = unit(media)
    return build_plan(tmp_path, [asset_unit], {asset_unit: metadata()})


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
    assert "Units: 1 (0 collection, 1 library, 0 orphan)" in summary
    assert "Actions: 1 (0 copy, 1 move)" in summary
    assert str(plan.root) in summary
    assert str(plan.actions[0].source.path) not in summary
    assert str(plan.actions[0].source.path) in details
    assert "move" in details


def test_summary_separates_orphan_units(tmp_path: Path) -> None:
    sidecar = source("capture.xmp", AssetRole.XMP)
    asset_unit = unit(sidecar)
    plan = build_plan(tmp_path, [asset_unit], {asset_unit: None})

    text = render_plan(plan)
    payload = load_payload(render_plan_json(plan))
    summary = cast("dict[str, object]", payload["summary"])

    assert "Units: 1 (0 collection, 0 library, 1 orphan)" in text
    assert summary["library_units"] == 0
    assert summary["orphan_units"] == 1


def test_color_rendering(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)

    plain = render_plan(plan, color=False)
    colored = render_plan(plan, color=True)

    assert "\x1b[" not in plain
    assert "\x1b[" in colored


def test_plan_json_contract(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)

    payload = load_payload(render_plan_json(plan))
    summary = cast("dict[str, object]", payload["summary"])
    units = cast("list[object]", payload["units"])
    unit = cast("dict[str, object]", units[0])
    actions = cast("list[object]", unit["actions"])
    action = cast("dict[str, object]", actions[0])

    assert payload["status"] == "planned"
    assert payload["root"] == str(plan.root)
    assert summary["actions"] == 1
    assert action["kind"] == "move"
    assert unit["timestamp"] == TIMESTAMP.isoformat()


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
