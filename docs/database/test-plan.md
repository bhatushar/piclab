# Test plan

The test suite protects the read-only contract, the metadata semantics, and the
fixture-backed repository behaviour. Tests are split into fast unit tests,
fixture-backed integration-style tests, and real-database tests gated by an
environment variable.

## Objectives

- Prove that every database connection rejects writes.
- Verify schema validation and version handling.
- Exercise row mapping, path resolution, and bulk chunking.
- Cover date fallback and timezone modes.
- Cover internal-tag filtering and all three tag shapes.
- Verify GPS, text language selection, and aggregate metadata.
- Exercise the facade and configuration factory.
- Keep the documentation structure and links valid.

## Test levels

```mermaid
flowchart TB
    Unit[Unit tests<br/>pure helpers, config, engine]
    Fixture[Fixture-backed tests<br/>repositories, services, facade]
    Real[Real-database tests<br/>gated by PICLAB_DIGIKAM_DB]
    Guard[Documentation guard<br/>links, reachability, docstrings]

    Unit --> Fixture --> Real
    Guard --> Unit
```

### Unit tests

Pure or near-pure behaviour:

- `tests/test_config.py`: discovery, precedence, validation, path resolution,
  album-root overrides.
- `tests/test_engine.py`: read-only engine behaviour, including WAL mode.
- `tests/digikam/test_mapping.py`: row conversion and date parsing.
- `tests/digikam/test_paths.py`: path matching and normalization.
- `tests/digikam/test_chunks.py`: id chunking.
- `tests/digikam/test_schema.py`: reflection, enums, and version validation.
- `tests/test_package.py`: package import smoke test.

### Fixture-backed tests

These use a generated SQLite database that mirrors the used digiKam schema.

- `tests/digikam/test_albums.py`: roots, albums, case-insensitive lookup, ambiguity.
- `tests/digikam/test_items.py`: lookup, filters, ordering, path enrichment, hashes.
- `tests/digikam/test_tag_index.py`: paths, internal propagation, forest building,
  cycles, ancestors, descendants.
- `tests/digikam/test_tags.py`: repository queries, assignment lookups, item-by-tag.
- `tests/digikam/test_tag_shapes.py`: flat, nested, and base shapes.
- `tests/digikam/test_dates.py`: fallback chain, original mode, UTC, `assume_tz`,
  bulk strictness, missing items.
- `tests/digikam/test_gps.py`: coordinates, missing numeric values, bulk results.
- `tests/digikam/test_text.py`: comment types, language preference, bulk results.
- `tests/digikam/test_metadata.py`: aggregate metadata and delegation.
- `tests/digikam/test_database.py`: facade lifecycle, config factory, root overrides,
  raw query helpers, schema rejection.

### Real-database tests

`tests/digikam/test_integration.py` runs only when `PICLAB_DIGIKAM_DB` is set.

- Confirms the database version.
- Reads an item, its date, and its tags.
- Verifies tag shapes and original date retrieval.
- Asserts that `CREATE TABLE` raises `sqlalchemy.exc.OperationalError`.

Run them with:

```sh
PICLAB_DIGIKAM_DB="$PWD/digiKam/digikam4.db" uv run --locked pytest tests/digikam/test_integration.py
```

### Documentation guard

`tests/test_docs.py` protects the documentation structure:

- Required documents exist.
- Relative Markdown links resolve.
- Every document is reachable from the documentation index.
- Every source module is referenced from the docs.
- Every source module and public top-level symbol has a docstring.
- Implementation-plan markers do not appear under `docs/`.

## Fixtures

`tests/digikam/conftest.py` provides:

| Fixture | Purpose |
| --- | --- |
| `library_root` | Temporary media root with a nested album folder. |
| `db_path` | Temporary SQLite database built from the fixture SQL. |
| `repository_db` | Open fixture database with repositories wired together. |
| `open_repository` | Factory that tracks and closes extra database handles. |

`tests/fixtures/digikam_schema.sql` creates the 11 tables used by the library
and a small deterministic dataset. `{{ROOT}}` is replaced with the temporary
library path before execution.

### Fixture dataset

| Item | Behaviour exercised |
| --- | --- |
| 1 `photo.jpg` | Visible image, creation date, assigned tag, internal tags, GPS. |
| 2 `clip.mp4` | Video, nested album, default and French comments, no numeric GPS. |
| 3 `trashed.jpg` | Trashed item with `album = NULL`; only a creation date among the date candidates, plus a tag assignment. |
| 4 `aware.jpg` | Stored offset `+05:30`; deep tag `Album/Trip`. |
| 5 `nodate.jpg` | No `ImageInformation` row; modification-date fallback. |

The tag fixture includes:

- An internal root with nested internal children.
- A `People` tree with two children.
- An `Album` tree with a `Trip` child.
- `TagProperties` rows marking internal tags.

## Traceability matrix

| Area | Primary tests |
| --- | --- |
| Config discovery and validation | `tests/test_config.py` |
| Read-only engine | `tests/test_engine.py`, `tests/digikam/test_integration.py` |
| Schema reflection and versions | `tests/digikam/test_schema.py`, `tests/digikam/test_database.py` |
| Row mapping and date parsing | `tests/digikam/test_mapping.py` |
| Path resolution | `tests/digikam/test_paths.py`, `tests/digikam/test_items.py`, `tests/digikam/test_albums.py` |
| Id chunking | `tests/digikam/test_chunks.py` plus bulk tests |
| Albums and roots | `tests/digikam/test_albums.py` |
| Items and filters | `tests/digikam/test_items.py` |
| Tag index and internal tags | `tests/digikam/test_tag_index.py` |
| Tag repository | `tests/digikam/test_tags.py` |
| Tag output shapes | `tests/digikam/test_tag_shapes.py` |
| Capture dates and timezones | `tests/digikam/test_dates.py` |
| GPS | `tests/digikam/test_gps.py` |
| Text and languages | `tests/digikam/test_text.py` |
| Aggregate metadata | `tests/digikam/test_metadata.py` |
| Facade and config factory | `tests/digikam/test_database.py` |
| Documentation structure | `tests/test_docs.py` |

## Edge cases covered

- Missing item ids in single and bulk APIs.
- Duplicate ids in bulk input.
- Items without `ImageInformation`.
- Naive and aware stored dates.
- UTC requested with and without `assume_tz`.
- Unknown timezone names.
- Internal tags at multiple depths.
- Visible tags below internal ancestors.
- Trashed items with no album path.
- Case-insensitive paths with ambiguous matches.
- Unicode and space-containing album and root paths.
- Empty id lists.
- Newer schema versions with `strict_version` on and off.

## Current gaps

The suite does not currently cover:

- Simultaneous reads while digiKam is actively writing. WAL opening and write
  rejection are covered, but not concurrent mutation during a read.
- Corrupted database files beyond missing tables and invalid versions.
- Large-library performance or memory benchmarks.
- Every possible digiKam schema version.

Add coverage when a change touches one of these areas.

## Adding tests

1. Prefer the fixture database for repository and service behaviour.
2. Keep the real database optional and gated by `PICLAB_DIGIKAM_DB`.
3. Assert externally visible behaviour, not SQL text.
4. Add a new fixture row only when the existing dataset cannot express the case.
5. Update the traceability matrix and, if needed, the design documents.
6. Run the full verification set.

## Definition of done

```sh
uv sync --locked
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked basedpyright
PICLAB_DIGIKAM_DB="$PWD/digiKam/digikam4.db" uv run --locked pytest tests/digikam/test_integration.py
```

All non-integration tests pass, integration tests pass when the environment
variable is set, lint and type checks are clean, and the documentation guard
passes.

## Related documents

- [Database library overview](index.md)
- [Design](design.md)
- [Usage guide](usage.md)
- [Configuration](configuration.md)
