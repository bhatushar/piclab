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

## Discovery and classification

Discovery walks `ROOT` recursively without following symlinks. Hidden entries,
symlinked files and directories, `library/`, `collection/`, and
`.piclab-organize/` are excluded. Non-media files are reported and left
untouched. File contents are never read during discovery.

Files are grouped into asset units by parent directory and case-folded source
stem. The role classifier lives in `src/piclab/organize/discovery.py` and uses
the extension constants in `src/piclab/organize/models.py`:

| Role | How it is recognized |
| --- | --- |
| `EDIT_EXPORT` | `<stem>.greycard.<ext>`, in any format. |
| `XMP` | `.xmp`; a preceding known media extension is recorded as the paired extension. |
| `GCD` | `.gcd`; a preceding known media extension is recorded as the paired extension. |
| `RAW` | A recognized raw extension. |
| `CAM_EXPORT` | A media file in a unit that also has a raw, GCD, edit, or another media candidate. |
| `STANDARD_MEDIA` | A standalone media file. |

A unit that contains only XMP and GCD files is an orphan unit. Two members with
the same role and extension in one unit are rejected as a validation error.

## Metadata resolution

`src/piclab/organize/metadata.py` reads metadata exclusively from the digiKam
database. It selects the most specific album root that contains the workspace,
indexes visible items by absolute path (with a casefold fallback for
case-insensitive filesystems), and resolves each unit:

- Timestamp: `creationDate`, then `digitizationDate`, then the `Images`
  modification date, using the existing wall-time semantics.
- Collection membership: any assigned tag whose leaf name is `Collection`.
- Labels: flat `Album/<label>` and `Event/<label>` tags. Album labels suppress
  Event labels, and multiple Album labels remain candidates for the interactive
  prompt.

All database-indexed members must agree on the capture second; disagreement is
a blocking error. Sidecars without database rows inherit their unit metadata.
A media unit with no database row is a blocking error, while a sidecar-only unit
is an orphan and needs no metadata.

## Naming and sequences

`src/piclab/organize/naming.py` creates canonical names of the form
`YYYYMMDD_HHMMSS[_xxx]`. All members of a unit share one stem. Raw extensions
keep their case, other media extensions are lower-cased, and XMP/GCD sidecars
keep a recognized paired extension such as `.ARW.xmp`. An edit export never
keeps `.greycard` in its final name.

When two members of one unit would collide in the same destination directory,
the primary display role keeps the bare name and the others receive `.edit`,
`.cam`, `.raw`, or `.media` before the extension. Identical role and extension
pairs are still rejected.

Units sharing a capture second all receive `_001`, `_002`, and so on. A lone
unit keeps the bare stem unless sequenced files already exist, in which case
the first free sequence is used. An existing bare stem aborts instead of being
renumbered. Sequences are checked across every destination directory the unit
needs.

## Routing and planning

`src/piclab/organize/routing.py` resolves destination directories and derivative
sets without mutating anything:

- Library: `<root>/library/<YYYY>/<MM>_<MonthName>/<DD>[_<label>]/`. All units
  from one date share a single day folder. An existing single day folder is
  reused; choosing a different label plans a rename only when the target name is
  free. Two existing folders for one date abort.
- Collection: `<root>/collection/<YYYY>/<event_dir>/`. A labeled event reuses
  the single existing `<YYYY>-..._<label>` folder, otherwise it is created as
  `<YYYY>-<MM>-<DD>_<label>` from the earliest date for that label in the year.
  Unlabeled units use `<YYYY>_Misc`. Multiple existing matches require a choice.
- Final export: an edit export wins, then a camera export, then a standalone
  standard media file. Multiple candidates of the winning role require a choice.
- Masters: raw files, GCD sidecars, non-final media, and XMP sidecars that do
  not follow the final export. A non-final camera export is a master. A
  `STANDARD_MEDIA`-only collection has no masters.

`src/piclab/organize/planner.py` combines discovery, metadata, naming, and
routing into one read-only plan. Interactive choices are passed as data; a
missing choice raises `InteractionRequiredError` instead of guessing. The
planner:

- names every member of a unit with one shared stem and reserves it across all
  of the unit's destinations;
- copies a collection final export to the library and moves it to `exports/`;
- copies XMP sidecars that follow the final export to the library and moves
  them to `exports/`, while XMP paired to a master stays with the masters;
- moves non-collection display files and their XMP sidecars to the library;
- leaves unselected media in place, lists GCD sidecars that lose their media
  as orphan candidates, and records `--keep-orphans`;
- records required day-folder renames, unknown files, and leftover source files.

## Execution and journal

`src/piclab/organize/executor.py` applies the plan and owns every mutation:

1. Create `library/`, `collection/`, and `.piclab-organize/`.
2. Write the initial journal atomically with source sizes and a plan hash.
3. Recheck each source, create destination directories, and move files with
   `os.replace`. A destination that already exists is never overwritten.
4. For a file needed in both places, copy it to a temporary file in the
   destination directory, fsync, verify size and SHA-256, rename it into the
   library, then move the original into `collection/.../exports/`.
5. Delete confirmed orphan sidecars only after a unit's destinations are in
   place.
6. Remove empty source directories bottom-up, keeping output roots, the journal
   directory, `ROOT`, and directories that still contain files.
7. Delete the journal after a fully successful run.

The journal lives at `<root>/.piclab-organize/journal.json` and records the
schema version, root, configuration and database diagnostics, plan hash,
options, per-unit source sizes, actions, statuses, and copied-file hashes. It is
written with a temporary file and `os.replace`. On failure or interruption the
journal and source files are kept for `--resume`; a missing, invalid, or
incompatible journal is rejected. `--resume` continues directly from the
journal, so it still works after some units have already moved. Cross-device
moves and directory renames raise `CrossDeviceMoveError` instead of falling
back to copy-delete.

Planned day-folder renames are applied before the journal is created. A failed
rename therefore leaves no journal behind and a fresh run can resolve the
remaining folders from the filesystem.

## Prompts and output

`src/piclab/organize/prompts.py` resolves decisions before the final plan:
multiple unit labels, same-day library labels, ambiguous Collection event
folders, non-Collection raw units, dual edit/camera exports, one ambiguous final
export, orphan sidecar deletion, and the final apply confirmation. Choices are
numbered and written to stderr. A custom label is sanitized by the planner.
Choosing to terminate a unit raises `RunCancelledError` and exits `2` without
changing files.

When `--non-interactive` is used, a missing decision raises
`InteractionRequiredError`; the CLI reports the question and its options on
stderr and exits `2` (or emits a JSON conflict with `--json`). `--yes` skips
only the final apply confirmation. Orphan sidecars are never deleted without
either `--keep-orphans` or an explicit deletion choice.

`src/piclab/organize/ui.py` renders the plan. The default summary shows counts,
unit destinations, and leftovers; `--details` adds every source-to-destination
action and every unknown, left-in-place, and orphan path. Color follows
`--color`, TTY detection, and `NO_COLOR`. The plan is paged through `PAGER`
(default `less -FRX`) only on a terminal and only without `--no-pager`.
`--json` disables color and paging and writes one JSON object to stdout.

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
- No writes to the digiKam database; rescan externally after a run.

## Related documents

- [Database library overview](../database/index.md)
- [Configuration](../database/configuration.md)
