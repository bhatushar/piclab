"""Interactive conflict resolution for the organizer.

Prompts are deliberately small and line-oriented. Every prompt writes to a
caller-supplied stream (stderr in the CLI) so the rendered plan and JSON output
keep stdout clean. When interaction is unavailable, a prompt raises
``InteractionRequiredError`` carrying the question and its choices instead of
guessing.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import TextIO

from .errors import (
    DestinationConflictError,
    InteractionRequiredError,
    RunCancelledError,
)
from .models import AssetRole, AssetUnit, SourceFile, UnitMetadata
from .naming import sanitize_label
from .planner import (
    ActionKind,
    DualExportDecision,
    OrganizePlan,
    PlanDecisions,
    RawDecision,
)
from .routing import (
    existing_day_entries,
    existing_event_directories,
    final_export_candidates,
)


class Prompter:
    """Read numbered choices from an input stream and write prompts to a stream.

    Attributes:
        interactive: Whether prompting is allowed.
    """

    __slots__: tuple[str, ...] = ("_input", "_output", "interactive")

    interactive: bool
    _input: TextIO
    _output: TextIO

    def __init__(
        self,
        *,
        interactive: bool = True,
        input_stream: TextIO | None = None,
        output_stream: TextIO | None = None,
    ) -> None:
        """Create a prompter.

        Args:
            interactive: When false, every prompt raises instead of reading.
            input_stream: Stream to read answers from. Defaults to ``sys.stdin``.
            output_stream: Stream to write questions to. Defaults to
                ``sys.stderr``.
        """
        self.interactive = interactive
        self._input = input_stream or sys.stdin
        self._output = output_stream or sys.stderr

    def choose(self, question: str, options: Sequence[str]) -> int:
        """Ask for one numbered option and return its zero-based index.

        Args:
            question: Question shown above the options.
            options: Non-empty option labels.

        Returns:
            The zero-based index of the selected option.

        Raises:
            InteractionRequiredError: If prompting is disabled or input ends.
            ValueError: If ``options`` is empty.
        """
        if not options:
            raise ValueError("A prompt needs at least one option")
        if not self.interactive:
            self._unavailable(question, options)
        while True:
            self._render_question(question, options)
            line = self._input.readline()
            if line == "":
                self._unavailable(question, options)
            text = line.strip()
            if text.isdigit():
                index = int(text) - 1
                if 0 <= index < len(options):
                    return index
            _ = self._output.write(f"Enter a number between 1 and {len(options)}.\n")
            self._output.flush()

    def ask(self, question: str, *, default: str | None = None) -> str:
        """Read a free-form answer, optionally with a default.

        Args:
            question: Question to show.
            default: Value returned when the answer is blank.

        Returns:
            The stripped answer, or ``default`` when the answer is blank.

        Raises:
            InteractionRequiredError: If prompting is disabled or input ends.
        """
        if not self.interactive:
            self._unavailable(question, ("<text>",))
        suffix = "" if default is None else f" [{default}]"
        _ = self._output.write(f"{question}{suffix}: ")
        self._output.flush()
        line = self._input.readline()
        if line == "":
            self._unavailable(question, ("<text>",))
        text = line.strip()
        if not text and default is not None:
            return default
        return text

    def confirm(self, question: str) -> bool:
        """Ask a yes/no question where the default is no.

        Args:
            question: Question to show.

        Returns:
            ``True`` only for an explicit yes.

        Raises:
            InteractionRequiredError: If prompting is disabled or input ends.
        """
        if not self.interactive:
            self._unavailable(question, ("yes", "no"))
        _ = self._output.write(f"{question} [y/N] ")
        self._output.flush()
        line = self._input.readline()
        if line == "":
            self._unavailable(question, ("yes", "no"))
        return line.strip().casefold() in {"y", "yes"}

    def _render_question(self, question: str, options: Sequence[str]) -> None:
        """Write a question and its numbered options."""
        _ = self._output.write(f"{question}\n")
        for index, option in enumerate(options, start=1):
            _ = self._output.write(f"  {index}. {option}\n")
        _ = self._output.write(f"Choice [1-{len(options)}]: ")
        self._output.flush()

    def _unavailable(self, question: str, options: Sequence[str]) -> None:
        """Raise a structured interaction error."""
        lines = [f"Interaction required: {question}"]
        lines.extend(f"  {index}. {option}" for index, option in enumerate(options, start=1))
        raise InteractionRequiredError("\n".join(lines))


def resolve_decisions(
    *,
    root: str | Path,
    units: Iterable[AssetUnit],
    metadata: Mapping[AssetUnit, UnitMetadata | None],
    prompter: Prompter,
) -> PlanDecisions:
    """Collect every interactive decision needed before planning.

    Units are examined in deterministic order. A user-termination choice raises
    ``RunCancelledError`` so the caller can stop before rendering or mutating
    anything.

    Args:
        root: Workspace root used to inspect existing destination folders.
        units: Discovered asset units.
        metadata: Resolved metadata per unit, or ``None`` for orphan units.
        prompter: Prompt interface, interactive or failing.

    Returns:
        Decisions ready to pass to :func:`piclab.organize.planner.build_plan`.

    Raises:
        DestinationConflictError: If a date already has multiple day folders.
        InteractionRequiredError: If a prompt is needed but unavailable.
        RunCancelledError: If the user chooses to terminate a unit.
    """
    ordered = tuple(sorted(units, key=lambda unit: unit.sort_key))
    workspace = Path(root).expanduser().resolve()
    unit_labels = _prompt_unit_labels(ordered, metadata, prompter)
    raw_choices, dual_choices = _prompt_media_choices(ordered, metadata, prompter)
    final_exports = _prompt_final_exports(ordered, metadata, prompter)
    day_labels = _prompt_day_labels(
        workspace,
        ordered,
        metadata,
        unit_labels,
        raw_choices,
        dual_choices,
        prompter,
    )
    event_directories = _prompt_event_directories(
        workspace,
        ordered,
        metadata,
        unit_labels,
        prompter,
    )
    return PlanDecisions(
        unit_labels=unit_labels,
        day_labels=day_labels,
        event_directories=event_directories,
        final_exports=final_exports,
        raw_choices=raw_choices,
        dual_export_choices=dual_choices,
    )


def prompt_orphan_deletion(plan: OrganizePlan, prompter: Prompter) -> bool:
    """Ask once whether orphan sidecars may be deleted.

    Args:
        plan: Planned routing with zero or more orphan sidecars.
        prompter: Prompt interface.

    Returns:
        ``True`` when the user chose deletion, otherwise ``False``.

    Raises:
        InteractionRequiredError: If prompting is disabled and deletion has not
            already been authorised by ``--keep-orphans``.
    """
    if plan.keep_orphans or not plan.orphan_sidecars:
        return False
    listing = "\n".join(f"  {source.path}" for source in plan.orphan_sidecars)
    question = (
        f"Orphan sidecar files:\n{listing}\n\n"
        f"Delete {len(plan.orphan_sidecars)} orphan sidecar file(s)?"
    )
    return prompter.choose(question, ("Delete them", "Keep them")) == 0


def prompt_apply(plan: OrganizePlan, prompter: Prompter) -> bool:
    """Ask for the final apply confirmation.

    Args:
        plan: Plan that is about to be applied.
        prompter: Prompt interface.

    Returns:
        ``True`` when the user confirms, otherwise ``False``.

    Raises:
        InteractionRequiredError: If prompting is disabled.
    """
    copies = sum(1 for action in plan.actions if action.kind is ActionKind.COPY)
    moves = len(plan.actions) - copies
    deletes = 0 if plan.keep_orphans else len(plan.orphan_sidecars)
    question = (
        f"Apply {len(plan.actions)} actions ({copies} copy, {moves} move) "
        f"and delete {deletes} orphan sidecar(s)?"
    )
    return prompter.choose(question, ("Apply", "Cancel")) == 0


def _prompt_unit_labels(
    units: tuple[AssetUnit, ...],
    metadata: Mapping[AssetUnit, UnitMetadata | None],
    prompter: Prompter,
) -> dict[AssetUnit, str | None]:
    """Resolve units whose digiKam metadata offers several labels."""
    labels: dict[AssetUnit, str | None] = {}
    for unit in units:
        resolved = metadata.get(unit)
        if resolved is None or len(resolved.label_candidates) < 2:
            continue
        candidates = resolved.label_candidates
        options = [f"Use label: {candidate}" for candidate in candidates]
        options.append("Enter a custom label")
        index = prompter.choose(
            f"Multiple labels for asset unit {unit.source_stem!r}",
            options,
        )
        if index == len(candidates):
            labels[unit] = prompter.ask("Custom label (blank to leave unlabeled)")
        else:
            labels[unit] = candidates[index]
    return labels


def _prompt_media_choices(
    units: tuple[AssetUnit, ...],
    metadata: Mapping[AssetUnit, UnitMetadata | None],
    prompter: Prompter,
) -> tuple[dict[AssetUnit, RawDecision], dict[AssetUnit, DualExportDecision]]:
    """Resolve non-Collection raw and dual-export units."""
    raw_choices: dict[AssetUnit, RawDecision] = {}
    dual_choices: dict[AssetUnit, DualExportDecision] = {}
    for unit in units:
        resolved = metadata.get(unit)
        if resolved is None or resolved.is_collection:
            continue
        if unit.files_with_role(AssetRole.RAW):
            index = prompter.choose(
                f"Non-collection asset unit {unit.source_stem!r} contains raw files",
                (
                    "Move the RAW and matching XMP to the library",
                    "Terminate and leave the unit in place",
                ),
            )
            if index == 1:
                raise RunCancelledError(f"Terminated non-collection raw unit {unit.source_stem!r}")
            raw_choices[unit] = RawDecision.MOVE
            continue
        if unit.files_with_role(AssetRole.EDIT_EXPORT) and unit.files_with_role(
            AssetRole.CAM_EXPORT
        ):
            index = prompter.choose(
                f"Non-collection asset unit {unit.source_stem!r} has both edit and camera exports",
                (
                    "Move both the edit and camera exports",
                    "Move only the edit export",
                    "Terminate and leave the unit in place",
                ),
            )
            if index == 2:
                raise RunCancelledError(
                    f"Terminated non-collection dual-export unit {unit.source_stem!r}"
                )
            dual_choices[unit] = (
                DualExportDecision.BOTH if index == 0 else DualExportDecision.EDIT_ONLY
            )
    return raw_choices, dual_choices


def _prompt_final_exports(
    units: tuple[AssetUnit, ...],
    metadata: Mapping[AssetUnit, UnitMetadata | None],
    prompter: Prompter,
) -> dict[AssetUnit, SourceFile]:
    """Resolve Collection units with several eligible final exports."""
    choices: dict[AssetUnit, SourceFile] = {}
    for unit in units:
        resolved = metadata.get(unit)
        if resolved is None or not resolved.is_collection:
            continue
        candidates = final_export_candidates(unit)
        if len(candidates) < 2:
            continue
        index = prompter.choose(
            f"Multiple final exports for collection unit {unit.source_stem!r}",
            [f"Use {candidate.name}" for candidate in candidates],
        )
        choices[unit] = candidates[index]
    return choices


def _prompt_day_labels(
    root: Path,
    units: tuple[AssetUnit, ...],
    metadata: Mapping[AssetUnit, UnitMetadata | None],
    unit_labels: Mapping[AssetUnit, str | None],
    raw_choices: Mapping[AssetUnit, RawDecision],
    dual_choices: Mapping[AssetUnit, DualExportDecision],
    prompter: Prompter,
) -> dict[date, str | None]:
    """Resolve one library day label per date."""
    labels_by_day: dict[date, set[str | None]] = defaultdict(set[str | None])
    for unit in units:
        resolved = metadata.get(unit)
        if resolved is None or not _needs_routing(unit, resolved, raw_choices, dual_choices):
            continue
        labels_by_day[resolved.timestamp.date()].add(_unit_label(unit, resolved, unit_labels))

    decisions: dict[date, str | None] = {}
    for day in sorted(labels_by_day, key=lambda value: value.isoformat()):
        incoming = sorted(
            labels_by_day[day],
            key=lambda value: ((value or "").casefold(), value or ""),
        )
        existing = existing_day_entries(root, day)
        if len(existing) > 1:
            names = ", ".join(entry.name for entry in existing)
            raise DestinationConflictError(
                f"Multiple library folders already exist for {day.isoformat()}: {names}"
            )
        existing_label = _label_from_day_name(day, existing[0].name) if existing else None
        if len(existing) == 1 and incoming == [existing_label]:
            continue
        if not existing and len(incoming) <= 1:
            continue

        values: list[str | None] = []
        options: list[str] = []
        if existing:
            _add_option(
                values,
                options,
                existing_label,
                f"Keep existing label: {_label_text(existing_label)}",
            )
        for label in incoming:
            if label == existing_label and existing:
                continue
            _add_option(values, options, label, f"Use label: {_label_text(label)}")
        _add_option(values, options, None, "Leave the day unlabeled")
        options.append("Enter a custom label")
        index = prompter.choose(
            f"Library folder label for {day.isoformat()}",
            options,
        )
        if index == len(values):
            decisions[day] = prompter.ask("Custom label (blank to leave unlabeled)")
        else:
            decisions[day] = values[index]
    return decisions


def _prompt_event_directories(
    root: Path,
    units: tuple[AssetUnit, ...],
    metadata: Mapping[AssetUnit, UnitMetadata | None],
    unit_labels: Mapping[AssetUnit, str | None],
    prompter: Prompter,
) -> dict[tuple[int, str | None], Path]:
    """Resolve ambiguous existing Collection event folders."""
    dates: dict[tuple[int, str | None], list[date]] = defaultdict(list[date])
    for unit in units:
        resolved = metadata.get(unit)
        if resolved is None or not resolved.is_collection:
            continue
        key = (resolved.timestamp.year, _unit_label(unit, resolved, unit_labels))
        dates[key].append(resolved.timestamp.date())

    choices: dict[tuple[int, str | None], Path] = {}
    for key, _values in sorted(dates.items(), key=lambda item: (item[0][0], item[0][1] or "")):
        year, label = key
        if label is None:
            continue
        matches = existing_event_directories(root, year, label)
        if len(matches) < 2:
            continue
        index = prompter.choose(
            f"Multiple event folders match {year} label {label!r}",
            [f"Reuse {path.name}" for path in matches],
        )
        choices[key] = matches[index]
    return choices


def _needs_routing(
    unit: AssetUnit,
    metadata: UnitMetadata,
    raw_choices: Mapping[AssetUnit, RawDecision],
    dual_choices: Mapping[AssetUnit, DualExportDecision],
) -> bool:
    """Return whether a unit will place files and needs a day label."""
    if metadata.is_collection:
        return True
    if unit.files_with_role(AssetRole.RAW):
        return raw_choices.get(unit) is RawDecision.MOVE
    if unit.files_with_role(AssetRole.EDIT_EXPORT) and unit.files_with_role(AssetRole.CAM_EXPORT):
        choice = dual_choices.get(unit)
        return choice is not None and choice is not DualExportDecision.TERMINATE
    return True


def _unit_label(
    unit: AssetUnit,
    metadata: UnitMetadata,
    unit_labels: Mapping[AssetUnit, str | None],
) -> str | None:
    """Return the effective sanitized label for one unit."""
    if unit in unit_labels:
        return sanitize_label(unit_labels[unit])
    candidates = metadata.label_candidates
    if len(candidates) > 1:
        names = ", ".join(candidates)
        raise InteractionRequiredError(
            f"Multiple labels for asset unit {unit.source_stem!r}: {names}"
        )
    return sanitize_label(candidates[0]) if candidates else None


def _add_option(
    values: list[str | None],
    options: list[str],
    value: str | None,
    label: str,
) -> None:
    """Add one prompt option unless its value is already present."""
    if value in values:
        return
    values.append(value)
    options.append(label)


def _label_text(label: str | None) -> str:
    """Return a display label for an optional folder label."""
    return "(unlabeled)" if label is None else label


def _label_from_day_name(day: date, name: str) -> str | None:
    """Return the label embedded in an existing day folder name."""
    prefix = f"{day.day:02d}"
    if name == prefix:
        return None
    return name[len(prefix) + 1 :]
