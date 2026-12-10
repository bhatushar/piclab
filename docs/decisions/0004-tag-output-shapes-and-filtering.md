# ADR 0004: Tag output shapes and internal filtering

- **Status:** accepted
- **Date:** 2026-12-10
- **Decision owners:** piclab maintainers

## Context

digiKam tags form a tree, but callers need different views: assigned tags with
paths, a connected forest for display, or bare names for matching. digiKam also
stores internal tags for color labels and similar machinery; exposing them by
default would surprise callers and clutter output.

## Decision

Expose three explicit tag shapes in `src/piclab/digikam/metadata/tags.py` and
hide internal tags by default in `src/piclab/digikam/repositories/tags.py`:

- Flat: assigned tags only, each with its full ancestral path.
- Nested: assigned tags plus connecting ancestors, without unrelated siblings.
- Base: bare `BaseTag(id, name)` values.
- Internal tags are detected from `TagProperties` and the
  `_Digikam_Internal_Tags_` root, and all descendants inherit the flag.
- Listing, search, tag-shape, and item-by-tag APIs hide internal tags by
  default; `include_internal=True` includes them.
- Direct id lookups such as `get_tag()` and `tag_path()` return the requested
  tag regardless.
- The tag index is rebuilt per operation rather than cached across calls,
  because digiKam may write while piclab reads.

## Alternatives considered

- **Return raw tag rows only:** Pushes path and tree construction onto every
  caller.
- **Return one nested shape for everything:** Makes simple name matching and
  flat display awkward.
- **Expose internal tags by default:** Leaks digiKam implementation details and
  changes result counts unexpectedly.
- **Cache the index across calls:** Faster, but can return stale data while
  digiKam is running.

## Consequences

### Positive

- Callers choose the shape that fits their use case.
- Internal tags do not appear unless requested.
- Each operation sees a consistent snapshot.

### Negative / trade-offs

- Rebuilding the index per operation costs time on tag-heavy workflows.
- Internal-tag filtering is not applied to direct id lookups, which callers
  must account for.

### Follow-up

- None.
