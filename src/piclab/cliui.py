"""Shared terminal helpers for piclab command-line tools.

Rendering functions stay with their own tool. This module only owns the
cross-cutting pieces: ANSI color decisions, pager output, and the structured
error object used by ``--json`` modes.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Final, TextIO

RESET: Final[str] = "\x1b[0m"
BOLD: Final[str] = "\x1b[1m"
RED: Final[str] = "\x1b[31m"
GREEN: Final[str] = "\x1b[32m"
YELLOW: Final[str] = "\x1b[33m"
BLUE: Final[str] = "\x1b[34m"

DEFAULT_PAGER: Final[str] = "less -FRX"
"""Pager used when ``PAGER`` is unset or empty."""


class ColorMode(StrEnum):
    """When ANSI color should be used."""

    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"


def resolve_color(
    mode: ColorMode,
    stream: TextIO,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return whether ANSI color should be written to ``stream``.

    ``always`` wins over terminal detection and ``NO_COLOR``. ``never`` always
    disables color. ``auto`` enables color only for a terminal without a
    ``NO_COLOR`` entry in the environment.

    Args:
        mode: Requested color mode.
        stream: Output stream that will receive the text.
        env: Environment mapping. Defaults to ``os.environ``.

    Returns:
        ``True`` when ANSI color should be emitted.
    """
    if mode is ColorMode.ALWAYS:
        return True
    if mode is ColorMode.NEVER:
        return False
    environment = os.environ if env is None else env
    if "NO_COLOR" in environment:
        return False
    return stream.isatty()


def _pager_command(command: list[str]) -> list[str]:
    """Enable mouse scrolling when the pager is ``less``.

    The extra option is passed only to the pager process. Neither ``os.environ``
    nor the caller's environment mapping is modified.
    """
    if not command or Path(command[0]).stem.casefold() != "less":
        return command
    if any(option in {"--mouse", "--no-mouse"} for option in command[1:]):
        return command
    return [*command, "--mouse"]


def write_output(
    text: str,
    *,
    stream: TextIO | None = None,
    no_pager: bool = False,
    env: Mapping[str, str] | None = None,
) -> None:
    """Write rendered text directly or through ``PAGER``.

    Paging is skipped when ``no_pager`` is set, when the stream is not a
    terminal, or when the pager cannot be started.

    Args:
        text: Complete rendered text, normally ending in a newline.
        stream: Destination stream. Defaults to ``sys.stdout``.
        no_pager: Disable paging even on a terminal.
        env: Environment mapping. Defaults to ``os.environ``.
    """
    target = sys.stdout if stream is None else stream
    if no_pager or not target.isatty():
        _write_direct(target, text)
        return

    environment = os.environ if env is None else env
    command = _pager_command(shlex.split(environment.get("PAGER", "").strip() or DEFAULT_PAGER))
    if not command:
        _write_direct(target, text)
        return
    try:
        completed = subprocess.run(
            command,
            input=text,
            text=True,
            stdout=target,
            check=False,
        )
    except OSError:
        _write_direct(target, text)
        return
    if completed.returncode != 0:
        _write_direct(target, text)


def render_error_json(message: str, exit_code: int, *, status: str = "error") -> str:
    """Render a machine-readable failure object.

    Args:
        message: Human-readable failure description.
        exit_code: Process exit status the CLI will return.
        status: Short machine-readable status such as ``error`` or ``conflict``.

    Returns:
        Indented JSON ending in a newline.
    """
    payload: dict[str, object] = {
        "status": status,
        "exit_code": exit_code,
        "error": message,
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _write_direct(stream: TextIO, text: str) -> None:
    """Write and flush text without paging."""
    _ = stream.write(text)
    stream.flush()
