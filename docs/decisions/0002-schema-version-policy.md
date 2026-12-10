# ADR 0002: Schema version compatibility policy

- **Status:** accepted
- **Date:** 2026-12-10
- **Decision owners:** piclab maintainers

## Context

digiKam changes its SQLite schema over time. piclab cannot migrate the
database, and it cannot assume that a newer schema keeps the columns it reads.
At the same time, refusing to open an older but compatible database would make
the library unnecessarily brittle.

## Decision

Treat digiKam schema version 17 as the tested version and apply these rules in
`src/piclab/digikam/schema.py`:

- Missing core tables raise `InvalidDatabaseError`.
- A missing or non-integer `Settings.DBVersion` raises `InvalidDatabaseError`.
- Versions older than 17 are accepted because the used columns are stable.
- Versions newer than 17 raise `UnsupportedSchemaError` by default.
- `strict_version=False` logs a warning and continues, leaving newer columns
  unhandled.

## Alternatives considered

- **Reject every version other than 17:** Simple, but breaks compatible older
  databases and ignores that version 17 only adds an unused column.
- **Accept every version silently:** Risks reading a schema whose columns have
  changed without any signal to the caller.
- **Attempt automatic migration:** Out of scope; digiKam owns the schema and
  piclab is read-only.

## Consequences

### Positive

- Callers get a clear failure for newer, potentially incompatible schemas.
- Older databases remain usable.
- The escape hatch is explicit and logged.

### Negative / trade-offs

- A newer schema may work in practice but still requires `strict_version=False`.
- The policy needs review whenever digiKam raises its schema version.

### Follow-up

- Re-verify the supported version and used columns before raising
  `SUPPORTED_DB_VERSION`.
