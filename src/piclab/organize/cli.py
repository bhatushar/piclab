"""Adapter for the ``piclab organize`` subcommand."""

# pyright: reportUnusedCallResult=false
# argparse registration calls return Action instances that are not used.

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import cast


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
        help="Write a machine-readable plan to stdout and never prompt.",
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
    root = cast("Path", args.root)
    print(
        f"piclab organize: organizer is not available in this build ({root})",
        file=sys.stderr,
    )
    return 1
