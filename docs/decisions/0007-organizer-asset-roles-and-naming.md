# ADR 0007: Organizer asset roles and canonical naming

- **Status:** accepted
- **Date:** 2026-12-10
- **Decision owners:** piclab maintainers

## Context

A capture can arrive as a raw file, a camera JPEG, an edited export, XMP and GCD
sidecars, or some combination. The organizer must group these files into one
asset unit, choose a display or final-export file, and assign stable names
without losing sidecar relationships or overwriting existing files. Filenames
also carry conventions that are not visible in generic extension lists, such as
`.greycard` edit markers and GCD files named after the paired raw extension.

## Decision

Classify members into six roles and derive names from the unit, not from the
original filename:

- Roles: `RAW`, `XMP`, `GCD`, `EDIT_EXPORT`, `CAM_EXPORT`, `STANDARD_MEDIA`.
- A `.greycard` segment before the final extension marks an edit export,
  regardless of media format.
- A media file is a camera export when its unit also contains a raw, GCD, edit,
  or another media candidate; a standalone media file remains standard media.
- Stems are grouped by parent directory and casefolded source stem.
- Canonical names are `<YYYYMMDD_HHMMSS>[_<xxx>]<suffix>`.
- Raw extension case is preserved. Standard media extensions are lower-cased.
- XMP and GCD keep their paired extension, for example `.RAF.xmp` or `.dng.gcd`.
- `.greycard` never appears in a final filename.
- Units sharing a capture second all receive sequences (`_001`, `_002`, …);
  bare and sequenced stems are never mixed.
- An existing bare stem aborts rather than being renumbered silently.
- Same-unit collisions in one destination keep the primary display role bare
  and add `.edit`, `.cam`, `.raw`, or `.media` to the others.
- A collection unit with only standard media and optional XMP uses the library
  plus `exports/`, with XMP copied to both places and no `masters/` folder.

## Alternatives considered

- **Keep `JPG_EDIT` and `JPG_CAM` style names:** preserves source clues but
  leaks workflow details and complicates sequence and collision handling.
- **Keep `.greycard` in the final name:** identifies the edit implicitly, but
  produces awkward names and makes edit/camera pairing less consistent.
- **Classify camera exports by extension only:** cannot distinguish a phone
  import from a camera JPEG in a mixed unit.
- **First-come bare naming:** simple, but creates mixed bare and sequenced stems
  for captures that share a second.
- **Create an empty `masters/` folder for standard-media-only collections:**
  adds a misleading folder with no masters.

## Consequences

### Positive

- Every member of a unit shares one timestamp stem.
- Names are stable and independent of camera filename conventions.
- Sidecar relationships survive GCD and XMP renaming.
- Existing destinations are never silently renumbered or overwritten.
- Standard-media-only collections avoid an empty masters directory.

### Negative / trade-offs

- The `.greycard` and paired-sidecar conventions are specific to the current
  workflow and must be documented.
- Two identical role and extension members in one unit remain a hard error.
- Multiple same-role camera exports need an interactive decision.

### Follow-up

- Add a deterministic ranking for multiple camera exports if such units become
  common.
- Consider an explicit `--renumber-existing` option if bare-stem aborts become
  disruptive.
