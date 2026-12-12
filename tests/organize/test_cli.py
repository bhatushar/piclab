from __future__ import annotations

import io
import json
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import pytest

from piclab.cli import main

from .factories import OrganizerFixture, write_file

TIMESTAMP = "2026-12-10T16:30:12"


@contextmanager
def workspace(
    tmp_path: Path,
    files: Mapping[str, bytes],
    *,
    collection: bool = False,
    albums: tuple[str, ...] = (),
) -> Generator[tuple[Path, Path]]:
    root = tmp_path / "workspace"
    root.mkdir()
    fixture = OrganizerFixture.create(tmp_path, root)
    try:
        fixture.add_root()
        fixture.add_album()
        item_ids: list[int] = []
        for name, data in files.items():
            write_file(root, name, data)
            if Path(name).suffix.casefold() in {".gcd", ".xmp"}:
                continue
            item_id = len(item_ids) + 1
            fixture.add_item(item_id, 1, name, creation_date=TIMESTAMP)
            item_ids.append(item_id)
        if collection:
            fixture.add_tag(100, "Collection")
            for item_id in item_ids:
                fixture.assign_tag(item_id, 100)
        if albums:
            fixture.add_tag(200, "Album")
            for offset, album in enumerate(albums, start=1):
                fixture.add_tag(200 + offset, album, parent_id=200)
                for item_id in item_ids:
                    fixture.assign_tag(item_id, 200 + offset)
        config = tmp_path / "piclab.toml"
        config.write_text(
            f'[digikam]\ndatabase = "{fixture.db_path}"\n',
            encoding="utf-8",
        )
        yield root, config
    finally:
        fixture.close()


def run_cli(
    root: Path,
    config: Path,
    *options: str,
    monkeypatch: pytest.MonkeyPatch,
    answer: str = "",
) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(answer))
    return main(["organize", str(root), "--config", str(config), *options])


def load_payload(text: str) -> dict[str, object]:
    return cast("dict[str, object]", json.loads(text))


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "organize" in capsys.readouterr().out


def test_top_level_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0


def test_organize_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["organize", "--help"])
    assert excinfo.value.code == 0


def test_unknown_subcommand_exits_two() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["unknown"])
    assert excinfo.value.code == 2


def test_organize_requires_a_root() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["organize"])
    assert excinfo.value.code == 2


def test_dry_run_renders_the_plan_and_mutates_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with workspace(tmp_path, {"capture.jpg": b"payload"}) as (root, config):
        status = run_cli(root, config, "--dry-run", monkeypatch=monkeypatch)

        assert status == 0
        assert (root / "capture.jpg").read_bytes() == b"payload"
        assert not (root / "library").exists()
        assert not (root / "collection").exists()
        output = capsys.readouterr().out
        assert "piclab organize plan" in output
        assert "Units: 1 (0 collection, 1 library)" in output
        assert "[library]" in output
        assert "Files to place: 1 (1 JPG)" in output


def test_yes_applies_the_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with workspace(tmp_path, {"capture.jpg": b"payload"}) as (root, config):
        status = run_cli(root, config, "--yes", monkeypatch=monkeypatch)

        assert status == 0
        assert not (root / "capture.jpg").exists()
        moved = list((root / "library").rglob("*.jpg"))
        assert len(moved) == 1
        assert moved[0].read_bytes() == b"payload"
        captured = capsys.readouterr()
        assert "Applied: 1 moved" in captured.out
        assert captured.err == ""


def test_non_interactive_requires_yes_for_the_final_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with workspace(tmp_path, {"capture.jpg": b"payload"}) as (root, config):
        status = run_cli(root, config, "--non-interactive", monkeypatch=monkeypatch)

        assert status == 2
        assert (root / "capture.jpg").exists()
        assert "Interaction required" in capsys.readouterr().err


def test_yes_does_not_skip_ambiguity_prompts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"capture.greycard.jpg": b"edit", "capture.jpg": b"camera"}
    with workspace(tmp_path, files) as (root, config):
        status = run_cli(root, config, "--yes", monkeypatch=monkeypatch)

        assert status == 2
        assert (root / "capture.greycard.jpg").exists()
        assert (root / "capture.jpg").exists()
        assert "both edit and camera" in capsys.readouterr().err


def test_dry_run_prompts_and_shows_both_exports(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"capture.greycard.jpg": b"edit", "capture.jpg": b"camera"}
    with workspace(tmp_path, files) as (root, config):
        status = run_cli(
            root,
            config,
            "--dry-run",
            "--details",
            monkeypatch=monkeypatch,
            answer="1\n",
        )

        output = capsys.readouterr().out
        assert status == 0
        assert "capture.greycard.jpg" in output
        assert "capture.jpg" in output
        assert (root / "capture.greycard.jpg").exists()
        assert (root / "capture.jpg").exists()


def test_json_writes_only_a_plan_and_does_not_mutate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with workspace(tmp_path, {"capture.jpg": b"payload"}) as (root, config):
        status = run_cli(root, config, "--json", monkeypatch=monkeypatch)

        output = capsys.readouterr().out
        payload = load_payload(output)
        summary = cast("dict[str, object]", payload["summary"])
        assert status == 0
        assert payload["status"] == "planned"
        assert summary["actions"] == 1
        assert (root / "capture.jpg").exists()
        assert not (root / "library").exists()


def test_json_reports_orphans_without_deleting_them(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"capture.jpg": b"payload", "capture.jpg.gcd": b"greycard"}
    with workspace(tmp_path, files) as (root, config):
        status = run_cli(root, config, "--json", monkeypatch=monkeypatch)

        payload = load_payload(capsys.readouterr().out)
        assert status == 0
        assert payload["orphan_sidecars"] == [str(root / "capture.jpg.gcd")]
        assert (root / "capture.jpg.gcd").exists()
        assert (root / "capture.jpg").exists()


def test_non_interactive_conflict_exits_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"capture.greycard.jpg": b"edit", "capture.jpg": b"camera"}
    with workspace(tmp_path, files) as (root, config):
        status = run_cli(root, config, "--non-interactive", monkeypatch=monkeypatch)

        assert status == 2
        assert "Interaction required" in capsys.readouterr().err


def test_json_conflict_is_machine_readable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"capture.greycard.jpg": b"edit", "capture.jpg": b"camera"}
    with workspace(tmp_path, files) as (root, config):
        status = run_cli(root, config, "--json", monkeypatch=monkeypatch)

        payload = load_payload(capsys.readouterr().out)
        assert status == 2
        assert payload["status"] == "conflict"
        assert payload["exit_code"] == 2
        assert "both edit and camera" in cast("str", payload["error"])


def test_orphans_require_confirmation_in_non_interactive_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"capture.jpg": b"payload", "capture.jpg.gcd": b"greycard"}
    with workspace(tmp_path, files) as (root, config):
        status = run_cli(root, config, "--non-interactive", monkeypatch=monkeypatch)

        assert status == 2
        assert (root / "capture.jpg").exists()
        assert (root / "capture.jpg.gcd").exists()
        assert "Orphan sidecar" in capsys.readouterr().err


def test_keep_orphans_allows_non_interactive_apply(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"capture.jpg": b"payload", "capture.jpg.gcd": b"greycard"}
    with workspace(tmp_path, files) as (root, config):
        status = run_cli(
            root,
            config,
            "--non-interactive",
            "--yes",
            "--keep-orphans",
            monkeypatch=monkeypatch,
        )

        assert status == 0
        assert (root / "capture.jpg.gcd").read_bytes() == b"greycard"
        assert not (root / "capture.jpg").exists()
        assert "Applied: 1 moved" in capsys.readouterr().out


def test_orphan_confirmation_deletes_when_approved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"capture.jpg": b"payload", "capture.jpg.gcd": b"greycard"}
    with workspace(tmp_path, files) as (root, config):
        status = run_cli(
            root,
            config,
            "--yes",
            monkeypatch=monkeypatch,
            answer="1\n",
        )

        assert status == 0
        assert not (root / "capture.jpg.gcd").exists()
        assert "1 orphan sidecar(s) deleted" in capsys.readouterr().out


def test_missing_root_exits_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    status = run_cli(
        tmp_path / "missing",
        tmp_path / "piclab.toml",
        monkeypatch=monkeypatch,
    )

    assert status == 2
    assert "does not exist" in capsys.readouterr().err


def test_resume_requires_a_journal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with workspace(tmp_path, {"capture.jpg": b"payload"}) as (root, config):
        status = run_cli(root, config, "--resume", monkeypatch=monkeypatch)

        assert status == 1
        assert "No journal" in capsys.readouterr().err


def test_resume_cannot_be_combined_with_dry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with workspace(tmp_path, {"capture.jpg": b"payload"}) as (root, config):
        status = run_cli(
            root,
            config,
            "--resume",
            "--dry-run",
            monkeypatch=monkeypatch,
        )

        assert status == 2
        assert "cannot be combined" in capsys.readouterr().err
