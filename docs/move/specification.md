# Move specification

This page is the authoritative behaviour reference for `piclab move`. The
[overview](index.md) covers usage and the code map; this page defines the rules
the implementation follows.

Planning is deterministic and read-only: the same source and destination trees
produce the same plan, and a blocked plan changes nothing.

## Root contract

- `SRC` and `DST` must exist and be directories after resolving symlinks and
  expanding `~`.
- `SRC` itself is never removed or renamed. Its contents move.
- `DST` must already exist. It is not created implicitly.
- `SRC` and `DST` may not be the same path, nested inside one another, or a
  filesystem root.
- Existing `.piclab-move` or `.piclab-organize` state inside either root blocks
  a fresh run. Finish or revert that state first.
- `DST` and every merged destination directory must report the same device as
  the destination root.

## Discovery

Planning walks `SRC` recursively with `os.scandir` without following symlinks.
Every entry is recorded with a path relative to `SRC`, its kind, `lstat` size,
modification time, mode, device, inode, and hard-link count.

Supported kinds are regular files, directories, and symlinks. Anything else,
including FIFOs, sockets, and device files, is an `unsupported-entry` issue.

Symlinks are leaves. They are moved by recreating the link itself; their target
is recorded, never followed.

Entries are sorted by relative POSIX path so output and journals are stable.

## Conflict matrix

Every source entry is compared with the corresponding destination path. The
plan is blocked when any of these hold:

| Condition | Issue |
| --- | --- |
| A source file or symlink name already exists at the destination as a file or symlink | `file-conflict` |
| A source directory collides with an existing destination file or symlink | `directory-conflict` |
| A source file or symlink collides with an existing destination directory | `directory-conflict` |
| Two source names collapse under case folding or Unicode normalization | `name-collision` |
| Two paths are hard links to one inode | `hardlink-set` |
| A source entry is a special file | `unsupported-entry` |
| The roots are identical, nested, or a filesystem root | `overlap` |
| A root is missing or is not a directory | `missing-path` |
| A merged destination directory is on another filesystem | `multiple-filesystems` |
| Cross-device bytes plus `--reserve-bytes` exceed free destination space | `insufficient-space` |
| An existing journal or organizer state is present | `active-journal` |
| A directory or entry cannot be read or statted | `unreadable` |

Directories merge: when the source directory and destination directory both
exist, the plan records the relative path in `merged_directories`. When the
destination directory is absent, it is recorded in `new_directories`. Files and
symlinks have no merge case; any existing destination name is a conflict.

Name collisions compare NFC-normalized, case-folded path components. This
catches `Trip` versus `trip` and composed versus decomposed accents that would
collide on a case-insensitive or normalization-insensitive destination.

The plan reports every issue it finds, not only the first. A plan is ready only
when its issue list is empty.

## Space and device checks

The planner records `free_bytes` from the destination filesystem and
`total_bytes` for all regular files. `cross_device_bytes` sums the regular files
whose recorded device differs from the destination device.

Only cross-device bytes consume additional destination space. The check is:

```text
cross_device_bytes + reserve_bytes <= free_bytes
```

This is a preflight estimate, not a reservation against concurrent writers.

## Execution phases

Execution has three phases: prepare, commit, and finalize.

### Journal creation

Before any mutation, the executor atomically creates `<DST>/.piclab-move` with
`mkdir`. Failure because the directory already exists raises
`ActiveJournalError`; a fresh run never reuses or resets an old journal.

The initial journal records schema version `1`, both roots, both device
identifiers, the verification mode, a plan hash, timestamps, every entry with
status `planned`, and an empty `created_directories` list. It is written with a
temporary file, `fsync`, `os.replace`, and a directory `fsync`.

### Prepare

Every cross-device file is copied into
`<DST>/.piclab-move/staging/<index:06d>`, where the index is its position in the
journal:

1. Verify the source still matches its recorded kind, size, and symlink target.
2. Copy to a temporary file in the staging directory with a 1 MiB buffer.
3. `fsync` the temporary file.
4. Verify the copy by size and, in `hash` mode, SHA-256.
5. Apply mode and modification time, and copy extended attributes on a
   best-effort basis.
6. Rename the temporary file to its staging name.
7. Record the digest and status `staged`, then rewrite the journal and fsync the
   staging directory.

Cross-device symlinks are recreated in staging and their target is read back to
confirm it.

Same-device entries are not staged. They are verified at commit time and moved
by a single rename. If prepare fails, such as when the source disconnects, no
destination filename exists and every source remains untouched.

### Commit

Destination directories are created parents-first. A destination path that
appeared as the wrong kind after planning raises `DestinationConflictError`.
Each created directory is appended to the journal before the next step.

Files and symlinks are then committed in journal order:

- **Same device:** verify the source, then `os.replace(source, target)`, fsync
  the parent directory, and mark the entry `done`. Inode, device, and size
  identify the moved entry during recovery.
- **Cross device:** if the staging copy still exists, rename it to the target
  and mark `placed`. Then verify the placed destination, remove the source,
  fsync the source parent, and mark `done`.

A source file is deleted only after `placed` verification succeeds. A process
that dies between the rename and the delete leaves both copies; `--resume`
recognizes the placed destination and completes the delete, while `--revert`
restores the source and removes the duplicate only after verifying both.

### Finalize

Empty source directories recorded in the journal are removed bottom-up. Directories
that appeared after planning are left alone. `SRC` itself is left in place.
Directories that still contain entries are reported as
`remaining_source_directories`. Finally the journal, staging area, lock, and
`.piclab-move` directory are removed.

## Journal schema

`journal.json` is an object with these fields:

| Field | Meaning |
| --- | --- |
| `schema_version` | Journal format version. The current version is `1`. |
| `source`, `destination` | Absolute roots this journal belongs to. |
| `source_device`, `destination_device` | Device identifiers recorded at planning time. |
| `verify` | `hash` or `size`. |
| `plan_hash` | Stable digest of the executable plan. |
| `created_at`, `updated_at` | ISO-8601 UTC timestamps. |
| `created_directories` | Destination-relative directories created by this run. |
| `entries` | One record per source entry. |

Each entry records `relative`, `kind`, `size`, `mtime_ns`, `mode`, `device`,
`inode`, `link_target`, `stage`, `sha256`, and `status`. Status values are:

| Status | Meaning |
| --- | --- |
| `planned` | Not started or fully restored. |
| `staged` | A verified cross-device copy exists in staging. |
| `placed` | The destination copy exists, but the source may still exist. |
| `done` | The destination copy is verified and the source copy is gone. |

Every journal write uses a temporary file in the journal directory and
`os.replace`, so a crash never leaves a partially written journal.

## Resume

`--resume` requires an existing journal and a recovery lock. The journal must
belong to the requested `SRC` and `DST` and use a supported schema.

Resume repeats prepare and commit against the recorded statuses. Completed
entries are re-verified, staged entries are checked or re-staged, and placed
entries finish their source deletion. A journal that records a staged entry
whose staging file is missing, but whose destination already holds the verified
bytes, is reconciled to `placed`.

## Revert

`--revert` requires the same journal and lock, and restores the source tree:

1. Recreate every recorded source directory, parents first.
2. Walk committed entries newest-first.
3. For `placed`/`done` entries, restore the source first. Same-device entries
   are renamed back. Cross-device files are copied to a temporary file,
   hash-verified, metadata-applied, and renamed into place. Symlinks are
   recreated from their recorded target.
4. Verify both copies before deleting either. If both already exist, delete the
   destination copy only after the source matches the journal.
5. Remove recorded `created_directories` that are still empty, deepest first.
6. Delete the journal and staging area.

Staged entries are removed from staging because their source was never touched.
`planned` entries need no work. Revert refuses to proceed when a source and
destination copy are both missing, or when the destination no longer matches
the journal.

## Verification modes

`--verify hash` (default) compares SHA-256 digests before the source is removed.
`--verify size` compares size only. Staged symlinks are always verified by
target. Hash verification is the safe default for irreplaceable media.

## Failure semantics

- A blocked plan never creates `.piclab-move`, never touches the destination,
  and never removes a source.
- A prepare failure leaves every source in place and a valid journal behind.
- A commit interruption never loses the only copy: every entry is either at its
  source, in staging, at its destination, or in both source and destination.
- A verification failure stops the run and preserves the journal for recovery.
- A source entry that changed, disappeared, or lost readability after planning
  stops the run before it is mutated.
- Unexpected destination content is never overwritten.
- Recovery is explicit. There is no automatic resume on the next apply.
