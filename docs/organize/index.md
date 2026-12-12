# Media organizer

`piclab organize` reorganizes an incoming media workspace into a dated
`library/` and an event-based `collection/`. Metadata comes exclusively from the
digiKam database; the organizer never parses media or XMP headers.

## Scope

- Discover media files and group them into asset units.
- Resolve capture time, Collection membership, and labels from digiKam.
- Build a deterministic plan before changing any file.
- Resolve ambiguous decisions interactively, or fail cleanly when running
  non-interactively.
- Apply same-filesystem moves, with copy-verify only for files needed in two
  destinations.

The full behaviour rules, including classification, naming, routing, prompts,
and execution, are in the [organizer specification](specification.md).

## Usage

```sh
piclab organize ROOT
piclab organize ROOT --dry-run
piclab organize ROOT --yes
piclab organize ROOT --non-interactive
piclab organize ROOT --keep-orphans
piclab organize ROOT --details
piclab organize ROOT --json
piclab organize ROOT --resume
```

| Option | Meaning |
| --- | --- |
| `ROOT` | Media workspace to organize. `library/` and `collection/` are created inside it. |
| `--config PATH` | Use a specific `piclab.toml`. |
| `--db PATH` | Read a specific digiKam database. |
| `--color {auto,always,never}` | Control ANSI color. Defaults to `auto`. |
| `--no-pager` | Do not page the rendered plan. |
| `--dry-run` | Plan and render the result without mutating the filesystem. |
| `--yes` | Skip only the final apply confirmation. |
| `--non-interactive` | Fail instead of prompting when a decision is required. |
| `--keep-orphans` | Keep orphan `.gcd` and `.xmp` sidecars. |
| `--details` | Render every planned file rather than the summary. |
| `--json` | Write a JSON plan to stdout instead of text and never prompt. Without `--resume`, it changes no files. |
| `--resume` | Continue an interrupted run from its journal. It cannot be combined with `--dry-run`. |

`--help` is available at both levels:

```sh
piclab --help
piclab organize --help
```

## Workflow and safety

The organizer plans first and mutates last:

1. Discover files and group them into asset units.
2. Resolve metadata from the digiKam database.
3. Report conflicts and prompt for unresolved decisions.
4. Render the final plan.
5. Confirm the apply step.
6. Move or copy files and maintain a journal for resume.

Diagnostics and prompts go to stderr. The plan and JSON output go to stdout.

Exit statuses are:

- `0`: success or a clean dry run.
- `1`: runtime, integrity, journal, or unsupported-filesystem failure.
- `2`: validation failure or an unresolved interaction.

The initial implementation assumes one local filesystem for `ROOT`. Cross-device
moves are reported explicitly rather than emulated.

```mermaid
flowchart LR
    Scan[discover and group] --> Metadata[resolve digiKam metadata]
    Metadata --> Decide[prompt for decisions]
    Decide --> Plan[build read-only plan]
    Plan --> Confirm[confirm]
    Confirm --> Apply[execute with journal]
    Apply --> Cleanup[clean up and report]
```

## Code map

| Source file | Role |
| --- | --- |
| `src/piclab/cli.py` | Top-level `piclab` parser and subcommand dispatch. |
| `src/piclab/organize/__init__.py` | Organizer package marker. |
| `src/piclab/organize/cli.py` | `organize` subcommand parser and execution adapter. |
| `src/piclab/organize/models.py` | Roles, extension constants, source files, asset units, and metadata models. |
| `src/piclab/organize/errors.py` | Organizer error hierarchy. |
| `src/piclab/organize/discovery.py` | Workspace scan, role classification, and asset-unit grouping. |
| `src/piclab/organize/metadata.py` | Database path index and unit metadata resolution. |
| `src/piclab/organize/naming.py` | Label sanitization, canonical names, role markers, and sequence allocation. |
| `src/piclab/organize/routing.py` | Library and collection directories, final exports, and master sets. |
| `src/piclab/organize/planner.py` | Decision data and deterministic plan construction. |
| `src/piclab/organize/prompts.py` | Interactive decisions, orphan deletion, and apply confirmation. |
| `src/piclab/organize/ui.py` | Color, pager, text plans, JSON plans, and result rendering. |
| `src/piclab/organize/executor.py` | Atomic moves, verified copies, journal, resume, renames, and cleanup. |

## Limitations and future enhancements

- No full-screen TUI. The interactive boundary is kept replaceable.
- No cross-device moves or separately configured library and collection roots.
  A future `--library-root` and `--collection-root` would require a verified
  copy-delete path.
- No writes to the digiKam database; rescan externally after a run.
- Existing bare-stem destinations abort rather than being renumbered.
  A future option could renumber explicitly.
- Existing split day folders abort rather than being merged. A future command
  could merge them explicitly.
- Multiple camera exports of the same role prompt today; a future policy could
  add deterministic ranking.
- Planning is in memory and execution is sequential. Revisit streaming and
  parallelism only if batch size or duration requires it.

## Related documents

- [Organizer specification](specification.md)
- [Organizer test plan](test-plan.md)
- [Database library overview](../database/index.md)
- [Configuration](../database/configuration.md)
- [Architecture decisions](../decisions/index.md)
