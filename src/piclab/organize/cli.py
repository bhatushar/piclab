"""Adapter for the ``piclab organize`` subcommand."""

# pyright: reportUnusedCallResult=false
# argparse registration calls return Action instances that are not used.

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path
from typing import cast

from piclab.config import PicLabConfig, load_config
from piclab.digikam import DigiKamDatabase, DigiKamError
from piclab.errors import ConfigError, PicLabError

from .discovery import discover
from .errors import (
    AmbiguousMetadataError,
    CrossDeviceMoveError,
    DestinationConflictError,
    ExecutionError,
    IntegrityError,
    InteractionRequiredError,
    JournalError,
    LabelConflictError,
    MetadataNotFoundError,
    MissingFinalExportError,
    RunCancelledError,
    UnsupportedSourceError,
    WithinUnitCollisionError,
)
from .executor import ExecutionResult, execute_plan, resume_execution
from .metadata import resolve_metadata
from .planner import build_plan
from .prompts import (
    Prompter,
    prompt_apply,
    prompt_orphan_deletion,
    resolve_decisions,
)
from .ui import (
    ColorMode,
    render_error_json,
    render_plan,
    render_plan_json,
    render_result,
    render_result_json,
    resolve_color,
    write_output,
)


def add_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],  # pyright: ignore[reportPrivateUsage]
) -> None:
    """Register the ``organize`` subcommand.

    Args:
        subparsers: Subparser collection owned by the top-level parser.
    """
    parser = subparsers.add_parser(
        "organize",
        help="Organize a media workspace into library/ and collection/.",
        description=(
            "Discover media in a workspace, resolve metadata from the digiKam "
            "database, preview the plan, and move or copy files into dated "
            "library/ and event-based collection/ folders."
        ),
    )
    parser.add_argument(
        "root",
        metavar="ROOT",
        type=Path,
        help="Media workspace to organize.",
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        type=Path,
        help="piclab.toml to use instead of the discovered configuration.",
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        type=Path,
        help="digiKam database to read instead of the configured path.",
    )
    parser.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto",
        help="Colorize output. Defaults to auto-detection.",
    )
    parser.add_argument(
        "--no-pager",
        action="store_true",
        help="Write the plan directly instead of using a pager.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan and render the result without changing any files.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the final apply confirmation.",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Fail instead of prompting when a decision is required.",
    )
    parser.add_argument(
        "--keep-orphans",
        action="store_true",
        help="Keep orphan sidecar files instead of listing them for deletion.",
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help="Render every planned file rather than the summary.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help=(
            "Write machine-readable JSON instead of text and never prompt. "
            "Without --resume, render a plan and change no files."
        ),
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Continue an interrupted run from its journal.",
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Execute the organizer for parsed command-line arguments.

    Args:
        args: Parsed ``organize`` arguments.

    Returns:
        A process exit status.
    """
    root = _path_option(args, "root")
    json_mode = _flag(args, "json")
    if root is None:
        return _fail("ROOT is required", json_mode=json_mode, code=2)
    try:
        if _flag(args, "resume"):
            return _run_resume(root, args, json_mode=json_mode)
        return _run_plan(root, args, json_mode=json_mode)
    except RunCancelledError as error:
        return _fail(str(error), json_mode=json_mode, code=2, status="cancelled")
    except (
        InteractionRequiredError,
        DestinationConflictError,
        MissingFinalExportError,
        MetadataNotFoundError,
        AmbiguousMetadataError,
        LabelConflictError,
        WithinUnitCollisionError,
        UnsupportedSourceError,
        ConfigError,
    ) as error:
        return _fail(str(error), json_mode=json_mode, code=2, status="conflict")
    except (
        IntegrityError,
        JournalError,
        CrossDeviceMoveError,
        ExecutionError,
        DigiKamError,
        OSError,
    ) as error:
        return _fail(str(error), json_mode=json_mode, code=1)
    except PicLabError as error:
        return _fail(str(error), json_mode=json_mode, code=1)
    except KeyboardInterrupt:
        return _fail(
            "Interrupted; rerun with --resume to continue.",
            json_mode=json_mode,
            code=1,
        )


def _run_plan(root: Path, args: argparse.Namespace, *, json_mode: bool) -> int:
    """Preflight, plan, render, confirm, and apply one workspace."""
    discovery = discover(root)
    config = _effective_config(args)
    with DigiKamDatabase.from_config(config=config) as database:
        metadata = resolve_metadata(database, discovery.root, discovery.units)
        db_path = database.path

    interactive = not (_flag(args, "non_interactive") or json_mode)
    prompter = Prompter(interactive=interactive)
    decisions = resolve_decisions(
        root=discovery.root,
        units=discovery.units,
        metadata=metadata,
        prompter=prompter,
    )
    plan = build_plan(
        discovery.root,
        discovery.units,
        metadata,
        decisions,
        keep_orphans=_flag(args, "keep_orphans"),
        unknown_files=discovery.unknown_files,
    )

    delete_orphans = False
    if not json_mode and not plan.keep_orphans:
        delete_orphans = prompt_orphan_deletion(plan, prompter)
        if not delete_orphans:
            plan = replace(plan, keep_orphans=True)

    color_mode = ColorMode(_option(args, "color") or ColorMode.AUTO.value)
    color = resolve_color(color_mode, sys.stdout)
    if json_mode:
        write_output(render_plan_json(plan), no_pager=True)
        return 0

    write_output(
        render_plan(plan, details=_flag(args, "details"), color=color),
        no_pager=_flag(args, "no_pager"),
    )
    if _flag(args, "dry_run"):
        return 0

    applies = bool(plan.actions) or bool(plan.directory_renames)
    if not plan.keep_orphans and plan.orphan_sidecars:
        applies = True
    if not applies:
        return 0
    if not _flag(args, "yes") and not prompt_apply(plan, prompter):
        _ = sys.stderr.write("piclab organize: apply cancelled; no files changed\n")
        sys.stderr.flush()
        return 2

    result = execute_plan(
        plan,
        config_source=str(config.source),
        db_path=db_path,
        delete_orphans=delete_orphans,
    )
    _write_result(result, json_mode=False)
    return 0


def _run_resume(root: Path, args: argparse.Namespace, *, json_mode: bool) -> int:
    """Resume a journaled run without rebuilding the plan."""
    if _flag(args, "dry_run"):
        return _fail(
            "--resume cannot be combined with --dry-run",
            json_mode=json_mode,
            code=2,
        )
    result = resume_execution(root)
    _write_result(result, json_mode=json_mode)
    return 0


def _write_result(result: ExecutionResult, *, json_mode: bool) -> None:
    """Write an execution result as text or JSON."""
    if json_mode:
        write_output(render_result_json(result), no_pager=True)
    else:
        write_output(render_result(result), no_pager=True)


def _effective_config(args: argparse.Namespace) -> PicLabConfig:
    """Load configuration and apply a command-line database override."""
    config = load_config(_path_option(args, "config"))
    database = _path_option(args, "db")
    if database is None:
        return config
    return replace(
        config,
        digikam=replace(config.digikam, database=database.expanduser().resolve()),
    )


def _fail(
    message: str,
    *,
    json_mode: bool,
    code: int,
    status: str = "error",
) -> int:
    """Report a handled failure and return its exit status."""
    if json_mode:
        write_output(
            render_error_json(message, code, status=status),
            no_pager=True,
        )
    else:
        _ = sys.stderr.write(f"piclab organize: {message}\n")
        sys.stderr.flush()
    return code


def _argument(args: argparse.Namespace, name: str) -> object:
    """Return one parsed argument without propagating ``Any``."""
    return cast("object", vars(args).get(name))


def _flag(args: argparse.Namespace, name: str) -> bool:
    """Return a parsed boolean flag."""
    return _argument(args, name) is True


def _option(args: argparse.Namespace, name: str) -> str | None:
    """Return a parsed string option."""
    value = _argument(args, name)
    return value if isinstance(value, str) else None


def _path_option(args: argparse.Namespace, name: str) -> Path | None:
    """Return a parsed path option."""
    value = _argument(args, name)
    return value if isinstance(value, Path) else None
