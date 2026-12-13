"""Command-line entry point and subcommand dispatcher for piclab."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import cast

from piclab.move import cli as move_cli
from piclab.organize import cli as organize_cli


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level ``piclab`` argument parser.

    Returns:
        A parser with every supported subcommand registered.
    """
    parser = argparse.ArgumentParser(
        prog="piclab",
        description="Tools for managing a photo and video library.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    organize_cli.add_parser(subparsers)
    move_cli.add_parser(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``piclab`` command line.

    Args:
        argv: Optional argument list. Defaults to ``sys.argv[1:]``.

    Returns:
        A process exit status.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    command = cast("str | None", vars(args).get("command"))

    if command == "organize":
        return organize_cli.run(args)
    if command == "move":
        return move_cli.run(args)

    parser.print_help()
    return 0
