# ADR 0006: Organizer metadata and execution model

- **Status:** accepted
- **Date:** 2026-12-10
- **Decision owners:** piclab maintainers

## Context

Organizing a media workspace moves irreplaceable files. Metadata can come from
embedded headers, XMP sidecars, the digiKam database, or a mixture, and each
choice creates different trust and failure modes. The execution model also needs
to tolerate interruption without leaving a half-moved workspace that cannot be
reconciled.

## Decision

Treat the digiKam database as the only metadata source and make mutation an
explicit, journaled second phase:

- Discovery and metadata resolution never read media or XMP file contents.
- The plan is built and rendered before any file changes.
- The user confirms the apply step; `--dry-run` stops before mutation.
- Moves use `os.replace` on the assumption that `ROOT` is one local filesystem.
- A file needed in both the library and a collection export is copied to a
  temporary file, fsynced, verified by size and SHA-256, renamed into place, and
  only then is the source moved.
- A plan hash, source sizes, destinations, statuses, and copy hashes are written
  to `<root>/.piclab-organize/journal.json` with atomic replacement.
- On failure or interruption the journal and sources are kept for `--resume`;
  after complete success the journal is deleted.
- A cross-device move or rename raises `CrossDeviceMoveError` instead of falling
  back to copy-delete.
- The digiKam database is opened read-only and is never written.

## Alternatives considered

- **Embedded media headers or XMP as a metadata source:** would require parsers,
  disagree with digiKam, and add a second source of truth.
- **Copy-verify every move:** would make interruption recovery slower and more
  complex without improving same-filesystem atomicity.
- **Immediate mutation without a plan:** shorter path, but no preview, no
  confirmation, and no deterministic review.
- **Cross-device support now:** needs copy-verify-delete, more failure states,
  and separate output roots; deferred until the workspace model requires it.
- **Delete the journal on failure:** would remove the only safe recovery record.

## Consequences

### Positive

- A dry run is indistinguishable from planning and changes nothing.
- The database remains the single authoritative metadata source.
- Interrupted runs can resume from recorded actions.
- Same-filesystem moves are atomic and verified.
- Uncertain filesystems and cross-device setups fail loudly.

### Negative / trade-offs

- Users must rescan digiKam after a run because stored paths are stale.
- The journal format is another compatibility surface.
- The current model does not support separate library and collection roots or
  cross-device moves.

### Follow-up

- Add a verified copy-delete path together with `--library-root` and
  `--collection-root` when outputs need to live on another filesystem.
