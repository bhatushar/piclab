# ADR 0008: Merge moves with verified cross-device execution

- **Status:** accepted
- **Date:** 2026-12-13
- **Decision owners:** piclab maintainers

## Context

Consolidating photo trees means moving the contents of one directory into
another while preserving the existing layout and merging shared folders. The
source and destination can be on different physical drives, and a move of
irreplaceable files must survive interruption or a drive disappearing mid-run.

A naive recursive move loses data in three ways: it may overwrite an existing
file, it may delete a source after an incomplete copy, and it leaves no record
of which entries were already placed if the process stops. Cross-device renames
also cannot be atomic, so they need an explicit copy-verify-delete path.

## Decision

Implement `piclab move SRC DST` as a two-phase, journaled merge:

- Directories with the same relative path merge. Any existing file-name
  collision blocks the whole run before mutation.
- Preflight is read-only and collects every blocking issue, including
  unsupported files, hard-link sets, name collisions, overlapping roots,
  multiple destination filesystems, and insufficient space.
- Same-filesystem entries move with one atomic `os.replace`.
- Cross-device entries are copied to `<DST>/.piclab-move/staging/`, fsynced,
  verified by size and SHA-256 by default, and only then renamed to their final
  name.
- The journal lives on the destination filesystem, so a source disconnect never
  removes the recovery record.
- A source is deleted only after its destination copy is durable and verified.
- `--resume` completes a partial run; `--revert` restores the source, verifying
  both copies before deleting either.
- Symlinks are moved as leaves. Special files and hard-link sets are rejected
  rather than silently altered.
- A recovery lock prevents concurrent recovery, with stale-lock replacement for
  dead local processes.

## Alternatives considered

- **Overwrite or suffix existing files:** convenient, but silently discards
  either the incoming or the existing photo and makes the result depend on
  hidden policy. Rejected in favour of an explicit conflict.
- **Copy everything, then delete the source tree:** simpler than a mixed path,
  but doubles I/O for same-device moves and loses atomic rename semantics.
- **Journal in the source root:** loses recovery state exactly when the source
  disconnects, which is the failure mode that matters most for removable media.
- **Rename the tree and merge later:** cannot merge into an existing destination
  and still keep one atomic operation per entry.
- **Automatic resume on the next apply:** hides an interrupted state and risks
  mixing two runs. Recovery stays explicit.
- **Preserve hard-link sets:** requires a second pass and a link map; rejecting
  them keeps every entry independent and verifiable.

## Consequences

### Positive

- A blocked plan is genuinely all-or-nothing.
- Interruption never leaves only a partial copy of any one file.
- Same-device moves stay fast and atomic.
- Cross-device moves are safe on removable and network storage within the
  limits of rename and `fsync`.
- Every partial state has a documented recovery path.

### Negative / trade-offs

- Users must resolve file conflicts outside the tool.
- Hard-linked files and special files are unsupported.
- The journal format is another compatibility surface.
- Cross-device staging temporarily needs free space for both the source and the
  verified copy.
- The destination must be a single filesystem, so mount points inside a merged
  tree are rejected.

### Follow-up

- Consider an explicit overwrite or renumbering policy if conflict resolution
  becomes a common workflow.
- Consider preserving hard-link sets when a concrete media workflow needs them.
