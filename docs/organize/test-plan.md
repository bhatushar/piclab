# Organizer test plan

The organizer suite verifies discovery, metadata resolution, naming, routing,
planning, execution, prompting, rendering, and the CLI contract. Tests are
self-contained: they use temporary workspaces and a temporary SQLite database,
never the real media tree or the configured digiKam database.

## Objectives

- Prove that discovery and classification follow the role rules without reading
  file contents.
- Verify that metadata comes only from the database and that disagreements fail
  instead of being guessed.
- Cover canonical names, role markers, and sequence allocation across every
  required destination.
- Exercise library and collection routing, including the standard-media-only
  collection rule and XMP duplication.
- Verify interactive decisions and the non-interactive failure mode.
- Prove that execution is atomic, journaled, resumable, and safe on failure.
- Keep the CLI output contract, exit statuses, color, pager, and JSON stable.
- Keep the documentation structure and source docstrings valid.

## Test levels

```mermaid
flowchart TB
    Unit[Unit tests<br/>discovery, naming, routing, prompts, UI]
    Fixture[Fixture-backed tests<br/>metadata and planner]
    Execution[Execution tests<br/>tmp_path, journal, filesystem]
    CLI[CLI tests<br/>in-process main with temp config]
    Real[Manual real-workspace dry run<br/>read-only, not part of pytest]
    Guard[Documentation guard<br/>links, reachability, docstrings]

    Unit --> Fixture --> Execution --> CLI
    CLI --> Real
    Guard --> Unit
```

### Unit tests

- `tests/organize/test_discovery.py`: greycard classification in several
  formats, paired XMP/GCD extensions, camera-export promotion, XMP-only standard
  media, orphan units, output-root exclusion by absolute path, roots named
  `library`, hidden and symlinked entries, unknown files, duplicate role and
  extension errors, and invalid roots.
- `tests/organize/test_naming.py`: label sanitization, the exact `.`/`..`
  guard, stem formatting, raw and standard extension normalization, role
  markers, same-unit collisions, and sequence allocation.
- `tests/organize/test_routing.py`: month and day paths, day-folder reuse and
  rename, multiple-folder and file-target aborts, event-directory reuse,
  creation, `_Misc`, and ambiguity, final-export priority, XMP following the
  export, and master sets.
- `tests/organize/test_prompts.py`: numbered input, defaults, non-interactive
  errors, unit labels, RAW and dual-export choices, final-export choice,
  same-day label choices, event-folder choice, orphan deletion, and apply
  confirmation.
- `tests/organize/test_ui.py`: color resolution and `NO_COLOR`, pager selection
  and fallback, summary counts, destination grouping for library and collection
  folders, `--details` expansion, leftover statuses, renames, column alignment
  and display width, JSON plan and result contracts, and error JSON.

### Fixture-backed tests

`tests/organize/conftest.py` provides a temporary `workspace` directory and an
`organizer` fixture. `tests/organize/factories.py` builds a temporary digiKam
database from `tests/fixtures/digikam_schema.sql`, removes the sample rows, and
adds roots, albums, items, tags, and assignments with helper methods.
`write_file()` and `make_dir()` create synthetic media and directories.

`tests/organize/test_metadata.py` covers:

- exact and casefolded path indexing;
- duplicate exact paths and ambiguous casefolded matches;
- creation, digitization, and modification timestamp fallbacks;
- preserved wall-time offsets;
- leaf `Collection` matching at any depth;
- flat Album and Event labels with Album priority;
- multiple label candidates;
- timestamp disagreement and missing timestamps;
- media units without database rows and sidecar-only units;
- sidecars inheriting unit metadata;
- workspaces outside every album root;
- the guarantee that metadata resolution does not read media contents.

`tests/organize/test_planner.py` uses the fake metadata mapping directly to
cover:

- non-collection standard media and XMP movement;
- extension-specific XMP names;
- dual edit/camera decisions;
- non-collection RAW decisions and resulting orphan GCDs;
- generic XMP staying with remaining media;
- orphan-only units and `--keep-orphans`;
- collection library copies, exports, masters, XMP duplication, and the
  standard-media-only collection without masters;
- missing and ambiguous final exports;
- same-day label conflicts, merging, reuse, and planned renames;
- event-directory ambiguity;
- shared sequence allocation;
- unknown files and leftovers.

### Execution tests

`tests/organize/test_executor.py` builds plans against `tmp_path` and verifies:

- single-destination atomic moves and empty-directory cleanup;
- collection copies to the library before the move to `exports/`;
- XMP copies in both destinations;
- no destination overwrite;
- journal creation, requirement, validation, plan-hash compatibility, and
  deletion after success;
- resume after partial moves, including skip logic for completed copies;
- source size changes and missing sources;
- temporary-file cleanup after a failed copy;
- `EXDEV` reporting with the source preserved;
- empty-directory removal with unknown files left behind;
- orphan deletion requiring confirmation, honoring `--keep-orphans`, and
  overriding it when deletion is explicitly authorized;
- day-folder renames applied before moves.

### CLI tests

`tests/organize/test_cli.py` invokes `piclab.cli.main()` in-process with a
temporary workspace, database, and configuration file:

- no arguments prints help and exits `0`;
- top-level and `organize` help exits `0`;
- unknown subcommands and a missing root exit `2`;
- dry-run renders a plan and mutates nothing;
- `--yes` applies the plan and still leaves ambiguity prompts active;
- non-interactive mode requires an explicit orphan decision and exits `2` for
  unresolved conflicts;
- `--json` writes only a plan, mutates nothing, and reports conflicts as JSON;
- orphan confirmation deletes when approved;
- `--keep-orphans` allows a non-interactive apply;
- `--resume` requires a journal and rejects `--dry-run`.

## Synthetic data rules

- Every organizer test uses `tmp_path`.
- Synthetic media files contain arbitrary bytes; tests never parse real media.
- The temporary database is built from the shared schema fixture and explicitly
  seeded rows.
- Planner, naming, and routing tests use a fake metadata mapping instead of a
  live database.
- No organizer test points at the real database or the real media tree.
- The existing real-database integration test remains opt-in and read-only.

## Coverage matrix

| Area | Primary tests |
| --- | --- |
| Role classification and grouping | `tests/organize/test_discovery.py` |
| Workspace exclusions and unknown files | `tests/organize/test_discovery.py`, `tests/organize/test_planner.py` |
| Path index and timestamp rules | `tests/organize/test_metadata.py` |
| Collection and label rules | `tests/organize/test_metadata.py` |
| Label sanitization and canonical names | `tests/organize/test_naming.py`, `tests/organize/test_planner.py` |
| Role markers and within-unit collisions | `tests/organize/test_naming.py` |
| Sequence allocation | `tests/organize/test_naming.py`, `tests/organize/test_planner.py` |
| Library day folders | `tests/organize/test_routing.py`, `tests/organize/test_planner.py` |
| Collection event folders | `tests/organize/test_routing.py`, `tests/organize/test_planner.py` |
| Final exports and masters | `tests/organize/test_routing.py`, `tests/organize/test_planner.py` |
| Standard-media-only collection | `tests/organize/test_routing.py`, `tests/organize/test_planner.py` |
| XMP routing and duplication | `tests/organize/test_routing.py`, `tests/organize/test_planner.py`, `tests/organize/test_executor.py` |
| Non-collection RAW and dual exports | `tests/organize/test_prompts.py`, `tests/organize/test_planner.py`, `tests/organize/test_cli.py` |
| Orphan confirmation and deletion | `tests/organize/test_prompts.py`, `tests/organize/test_planner.py`, `tests/organize/test_executor.py`, `tests/organize/test_cli.py` |
| Atomic moves and verified copies | `tests/organize/test_executor.py` |
| Journal and resume | `tests/organize/test_executor.py`, `tests/organize/test_cli.py` |
| Failure safety and `EXDEV` | `tests/organize/test_executor.py` |
| CLI arguments and exit codes | `tests/organize/test_cli.py` |
| Color, pager, grouped text, and JSON rendering | `tests/organize/test_ui.py`, `tests/organize/test_cli.py` |
| Documentation structure | `tests/test_docs.py` |

## Real-workspace smoke check

The real batch is validated manually and only in read-only mode. Use the
configured database and a workspace below a configured album root:

```sh
uv run --locked piclab organize <workspace> --dry-run --no-pager
```

Confirm that:

- discovery reports the expected asset units and no unknown media;
- the plan shows library and collection destinations without creating them;
- library and collection groups include unit and file counts, and `--details`
  lists each planned file under its destination;
- collection units copy their final export to the library and move it to
  `exports/`;
- sidecars that follow an export appear in both destinations;
- orphan sidecars, left-in-place files, and unknown files appear under
  `[leftovers]`, and orphan sidecars require a decision;
- planned day-folder renames appear even without `--details`;
- no existing output folder is renamed or merged unexpectedly;
- sequences appear only for duplicate capture seconds.

A non-interactive `--json` run is useful for inspecting conflicts, but exits `2`
when the batch needs a decision. It never mutates the workspace. Manual
validation is not part of pytest and does not assert fixed batch counts; record
counts and follow-up issues in the run report instead.

## Current gaps

The suite does not currently cover:

- concurrent digiKam writes during a run;
- files that change content without changing size between planning and apply;
- very large workspaces that would stress in-memory planning;
- filesystem implementations with unusual case-sensitivity or rename semantics;
- multiple camera exports of the same role beyond the existing prompting path;
- a full-screen TUI, which is out of scope.

Add coverage when a change touches one of these areas.

## Adding tests

1. Build the smallest synthetic workspace that expresses the behaviour.
2. Prefer the fake metadata mapping for planner, naming, and routing tests.
3. Use the fixture database only when the database behaviour is under test.
4. Assert observable paths, names, statuses, and output rather than private
   implementation details.
5. Add a regression test for every fixed bug.
6. Update this plan and the [specification](specification.md) when a rule
   changes.
7. Run the full verification set.

## Definition of done

```sh
uv sync --locked
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked basedpyright
```

CLI smoke checks:

```sh
uv run --locked piclab --help
uv run --locked piclab organize --help
uv run --locked piclab organize <synthetic-root> --dry-run
```

All tests pass, lint and type checks are clean, the documentation guard passes,
and CLI help and a read-only dry run behave as documented.

## Related documents

- [Media organizer overview](index.md)
- [Organizer specification](specification.md)
- [Database test plan](../database/test-plan.md)
