"""Interactive confirmation for the ``piclab move`` command."""

from __future__ import annotations

import sys

from .models import MovePlan


def confirm_apply(plan: MovePlan) -> bool:
    """Ask for the final apply confirmation.

    Args:
        plan: Ready plan whose counts are shown in the prompt.

    Returns:
        ``True`` when the user answers yes.
    """
    files = len(plan.files)
    directories = len(plan.entries) - files
    entry_noun = "entry" if files == 1 else "entries"
    directory_noun = "directory" if directories == 1 else "directories"
    message = f"Move {files} {entry_noun} and merge {directories} {directory_noun}? [y/N] "
    _ = sys.stderr.write(message)
    _ = sys.stderr.flush()
    answer = sys.stdin.readline().strip().casefold()
    return answer in {"y", "yes"}
