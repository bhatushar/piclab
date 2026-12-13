"""Adapter for the ``piclab move`` subcommand."""

# pyright: reportUnusedCallResult=false
# argparse registration calls return Action instances that are not used.

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import cast

from piclab.cliui import ColorMode, render_error_json, resolve_color, write_output
from piclab.errors import PicLabError

from .discovery import plan_move
from .errors import (
    ActiveJournalError,
    DestinationConflictError,
    ExecutionError,
    IntegrityError,
    JournalError,
    LockError,
    SourceChangedError,
    SourceUnavailableError,
)
from .executor import execute_move, resume_move, revert_move
from .models import MoveOptions, MoveResult, VerifyMode
from .prompts import confirm_apply
from .ui import render_plan, render_plan_json, render_result, render_result_json


def add_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],  # pyright: ignore[reportPrivateUsage]
) -> None:
    """Register the ``move`` subcommand.

    Args:
        subparsers: Subparser collection owned by the top-level parser.
    """
    parser = subparsers.add_parser(
        "move",
        help="Move everything inside SRC into DST, merging directories.",
        description=(
            "Move every entry inside SRC into DST. Directories with the same "
            "relative path merge; any file collision blocks the run before "
            "anything changes. Cross-device copies are verified and a journal "
            "supports --resume and --revert."
        ),
    )
    parser.add_argument(
        "source",
        metavar="SRC",
        type=Path,
        help="Source directory whose contents are moved. It is left in place.",
    )
    parser.add_argument(
        "destination",
        metavar="DST",
        type=Path,
        help="Existing destination directory that receives the contents.",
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
        "--json",
        action="store_true",
        help=(
            "Write machine-readable JSON instead of text and never prompt. "
            "Without --resume or --revert this renders a plan and changes no files."
        ),
    )
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument(
        "--resume",
        action="store_true",
        help="Continue an interrupted run from its journal.",
    )
    recovery.add_argument(
        "--revert",
        action="store_true",
        help="Reverse an interrupted run, restoring the source.",
    )
    parser.add_argument(
        "--verify",
        choices=("hash", "size"),
        default="hash",
        help=(
            "How cross-device copies are verified before the source is removed. Defaults to hash."
        ),
    )
    parser.add_argument(
        "--reserve-bytes",
        type=int,
        default=0,
        metavar="BYTES",
        help="Keep at least BYTES free on the destination during preflight.",
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help="List every planned entry.",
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
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Execute the move command for parsed arguments.

    Args:
        args: Parsed ``move`` arguments.

    Returns:
        A process exit status.
    """
    source = _path_option(args, "source")
    destination = _path_option(args, "destination")
    json_mode = _flag(args, "json")
    if source is None or destination is None:
        return _fail("SRC and DST are required", json_mode=json_mode, code=2)
    reserve_bytes = _int_option(args, "reserve_bytes")
    if reserve_bytes is None or reserve_bytes < 0:
        return _fail("--reserve-bytes must be zero or greater", json_mode=json_mode, code=2)

    try:
        if _flag(args, "resume"):
            return _run_recovery(source, destination, args, json_mode=json_mode, revert=False)
        if _flag(args, "revert"):
            return _run_recovery(source, destination, args, json_mode=json_mode, revert=True)
        return _run_plan(
            source,
            destination,
            args,
            json_mode=json_mode,
            reserve_bytes=reserve_bytes,
        )
    except (ActiveJournalError, LockError) as error:
        return _fail(str(error), json_mode=json_mode, code=2, status="conflict")
    except (DestinationConflictError, SourceChangedError) as error:
        return _fail(str(error), json_mode=json_mode, code=1, status="conflict")
    except (
        IntegrityError,
        JournalError,
        SourceUnavailableError,
        ExecutionError,
        PicLabError,
        OSError,
    ) as error:
        return _fail(str(error), json_mode=json_mode, code=1)
    except KeyboardInterrupt:
        return _fail(
            "Interrupted; rerun with --resume to continue or --revert to restore the source.",
            json_mode=json_mode,
            code=1,
        )


def _run_plan(
    source: Path,
    destination: Path,
    args: argparse.Namespace,
    *,
    json_mode: bool,
    reserve_bytes: int,
) -> int:
    """Preflight, render, confirm, and apply one move."""
    options = MoveOptions(
        verify=VerifyMode(_option(args, "verify") or VerifyMode.HASH.value),
        reserve_bytes=reserve_bytes,
    )
    plan = plan_move(source, destination, options=options)
    details = _flag(args, "details")
    if json_mode:
        write_output(render_plan_json(plan), no_pager=True)
        return 0 if plan.ready else 2

    color = resolve_color(
        ColorMode(_option(args, "color") or ColorMode.AUTO.value),
        sys.stdout,
    )
    write_output(
        render_plan(plan, details=details, color=color),
        no_pager=_flag(args, "no_pager"),
    )
    if not plan.ready:
        return 2
    if not plan.entries:
        return 0
    if _flag(args, "dry_run"):
        return 0
    if not _flag(args, "yes"):
        if not sys.stdin.isatty():
            return _fail(
                "Confirmation is required; rerun with --yes or use --dry-run",
                json_mode=False,
                code=2,
                status="cancelled",
            )
        if not confirm_apply(plan):
            _ = sys.stderr.write("piclab move: cancelled; no files changed\n")
            sys.stderr.flush()
            return 2

    result = execute_move(plan)
    _write_result(result, json_mode=False, reverted=False)
    return 0


def _run_recovery(
    source: Path,
    destination: Path,
    args: argparse.Namespace,
    *,
    json_mode: bool,
    revert: bool,
) -> int:
    """Resume or revert a journaled run."""
    if _flag(args, "dry_run"):
        return _fail(
            "--dry-run cannot be combined with --resume or --revert",
            json_mode=json_mode,
            code=2,
        )
    result = revert_move(source, destination) if revert else resume_move(source, destination)
    _write_result(result, json_mode=json_mode, reverted=revert)
    return 0


def _write_result(result: MoveResult, *, json_mode: bool, reverted: bool) -> None:
    """Write an execution result as text or JSON."""
    if json_mode:
        write_output(render_result_json(result, reverted=reverted), no_pager=True)
    else:
        write_output(render_result(result, reverted=reverted), no_pager=True)


def _fail(
    message: str,
    *,
    json_mode: bool,
    code: int,
    status: str = "error",
) -> int:
    """Report a handled failure and return its exit status."""
    if json_mode:
        write_output(render_error_json(message, code, status=status), no_pager=True)
    else:
        _ = sys.stderr.write(f"piclab move: {message}\n")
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


def _int_option(args: argparse.Namespace, name: str) -> int | None:
    """Return a parsed integer option."""
    value = _argument(args, name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _path_option(args: argparse.Namespace, name: str) -> Path | None:
    """Return a parsed path option."""
    value = _argument(args, name)
    return value if isinstance(value, Path) else None
