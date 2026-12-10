# ADR 0003: Wall-time date semantics

- **Status:** accepted
- **Date:** 2026-12-10
- **Decision owners:** piclab maintainers

## Context

digiKam stores capture dates as text, usually without a timezone. Converting a
naive value to UTC requires a zone, and guessing one would silently shift every
timestamp. `ImageInformation.timeZone` is not a usable offset source in
observed databases.

## Decision

Preserve stored wall time and make UTC conversion explicit in
`src/piclab/digikam/metadata/dates.py`:

- Read date columns as text and parse them without dropping a stored offset.
- The fallback order is creation, digitization, then modification date.
- `TimeZoneMode.ORIGINAL` returns the stored wall time unchanged.
- `TimeZoneMode.UTC` uses a stored offset when present.
- A naive value is converted only with an explicit `assume_tz` zone name or
  `tzinfo`.
- Bulk `strict=False` maps unresolved items to `None`; an invalid zone name
  still raises `TimezoneUnavailableError`.
- `assume_tz` with `ORIGINAL` mode raises `ValueError`.

## Alternatives considered

- **Assume UTC for naive values:** Produces plausible but wrong instants for
  most users.
- **Use the machine's local timezone:** Makes results depend on the host and
  hides the ambiguity.
- **Use `ImageInformation.timeZone`:** The column is not a reliable offset in
  observed databases.

## Consequences

### Positive

- The library never invents a timezone.
- Local-date filtering and display match what digiKam shows.
- Ambiguity surfaces as a specific error rather than a wrong value.

### Negative / trade-offs

- Callers who need UTC must supply a zone or rely on a stored offset.
- `strict=False` bulk results can contain `None` for existing items.

### Follow-up

- Revisit `ImageInformation.timeZone` if a future digiKam version populates it
  reliably.
