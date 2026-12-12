# ADR 0005: piclab subcommands and guided CLI UX

- **Status:** accepted
- **Date:** 2026-12-10
- **Decision owners:** piclab maintainers

## Context

piclab began as a library with a placeholder entry point. The media organizer
adds a user-facing workflow that needs configuration loading, database access,
interactive decisions, a preview, and safe execution. A full-screen TUI would be
expensive for the current conflict volume, while several separate executables
would duplicate shared wiring and make the command surface inconsistent.

## Decision

Use one `piclab` executable with subcommands:

- The console script points at `piclab.cli:main`.
- `piclab organize` is the first subcommand.
- Shared configuration, digiKam access, exit-status conventions, and help live
  at the top level.
- The organizer is a guided line-oriented CLI: prompts go to stderr, the plan
  goes to stdout, and paging and color are optional.
- `--json` provides a machine-readable, non-interactive plan path.
- `--non-interactive` turns any required prompt into exit status `2`.
- `--dry-run` plans without mutating, and `--yes` skips only the final apply
  confirmation.
- No full-screen TUI is added now. Rendering and prompting stay behind the
  `src/piclab/organize/ui.py` and `src/piclab/organize/prompts.py` boundaries
  so a future front end can replace them.

## Alternatives considered

- **Separate executables:** avoids one dispatcher, but duplicates config, help,
  error handling, and future shared options.
- **Full-screen Textual TUI:** richer conflict handling, but adds a dependency
  and substantial interaction design before the batch size justifies it.
- **Apply immediately without a preview:** simpler, but unsafe for irreversible
  moves and incompatible with review and dry runs.
- **Prompt only in a TUI:** would make scripting and non-interactive use a
  second-class path.

## Consequences

### Positive

- One command surface with consistent help and exit statuses.
- The plan remains reviewable and scriptable through text and JSON.
- The UI can evolve without changing the planner or executor.

### Negative / trade-offs

- Line-oriented prompts are less convenient than a full-screen interface for
  large conflict volumes.
- The top-level dispatcher must grow carefully as subcommands are added.

### Follow-up

- Revisit a `--tui` front end if interactive conflicts become frequent enough
  to justify the dependency and design cost.
