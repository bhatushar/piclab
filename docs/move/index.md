# Move and merge trees

`piclab move SRC DST` moves everything *inside* `SRC` into an existing
`DST`, merging directory trees. It is the tool for consolidating a card dump,
a second disk, or a partial export into a photo library without flattening the
layout.

`SRC` itself is left in place. Directories with the same relative path merge;
any file-name collision blocks the whole run before a single byte changes.

## Scope

- Move files, directories, and symlinks from `SRC` into `DST`.
- Merge existing directories and create missing ones.
- Refuse file conflicts, directory/file collisions, hard-link sets, special
  files, and names that collapse under case folding or Unicode normalization.
- Move within one filesystem with atomic renames.
- Move across filesystems with verified copy-verify-delete staging.
- Keep a durable journal so an interrupted run can be resumed or reverted.
- Never delete a source until a verified destination copy exists.

The full rules are in the [move specification](specification.md).

## Usage

```sh
piclab move /Volumes/Card/DCIM /photos/library
piclab move /Volumes/Card/DCIM /photos/library --dry-run
piclab move /Volumes/Card/DCIM /photos/library --yes
piclab move /Volumes/Card/DCIM /photos/library --details
piclab move /Volumes/Card/DCIM /photos/library --json
piclab move /Volumes/Card/DCIM /photos/library --resume
piclab move /Volumes/Card/DCIM /photos/library --revert
```

| Option | Meaning |
| --- | --- |
| `SRC` | Source directory whose contents are moved. The directory itself is kept. |
| `DST` | Existing destination directory that receives the contents. |
| `--dry-run` | Plan and render without changing any file. |
| `--yes` | Skip the final apply confirmation. |
| `--json` | Write a machine-readable plan and never prompt. Without `--resume` or `--revert`, it changes no files. |
| `--resume` | Continue an interrupted run from its journal. |
| `--revert` | Reverse a journaled run, restoring the source tree. |
| `--verify {hash,size}` | How cross-device copies are verified before removing the source. Defaults to `hash`. |
| `--reserve-bytes BYTES` | Require at least `BYTES` free on the destination at preflight. |
| `--details` | List every planned entry. |
| `--color {auto,always,never}` | Control ANSI color. Defaults to `auto`. |
| `--no-pager` | Render the plan directly instead of through `PAGER`. |

`--resume` and `--revert` are mutually exclusive and cannot be combined with
`--dry-run`. `--help` is available at both levels:

```sh
piclab --help
piclab move --help
```

## Plan output

The text plan summarizes the work and groups the merged directories:

```text
piclab move plan
Source: /Volumes/Card/DCIM
Destination: /photos/library
Mode: cross-device copy-verify-delete
Entries: 128 files, 12 directories, 2 symlinks
Bytes: 48.2 GiB total, 48.2 GiB cross-device
Free space: 1.4 TiB
Merged directories: 3
New directories: 9

[merges]
    2026
    2026/12_December
    2026/12_December/10_Trip
```

`--details` adds one line per entry with its kind:

```text
[entries]
    2026/12_December/10_Trip/IMG_0100.JPG   [file]
    2026/12_December/10_Trip/link.txt       [symlink]
```

When the plan is blocked, the report lists every issue instead of a partial
plan, and nothing is moved:

```text
[conflicts]
    2026/12_December/10_Trip/IMG_0100.JPG  [file-conflict] Destination file already exists

Blocked: 1 issue(s); nothing will be moved.
```

`--json` emits the same information as a stable object with `status`,
`source`, `destination`, device and verification fields, a `summary` block,
every `issue`, the merged and new directory lists, and every entry.

## Applying a move

`piclab move` is deliberately two-phase:

1. Preflight scans `SRC` read-only and compares it with `DST`.
2. Blocking issues stop the command; nothing is created, renamed, or deleted.
3. The plan is rendered and, unless `--yes` is given, confirmed.
4. Cross-device entries are staged, verified, and fsynced.
5. Entries are committed by atomic rename; source files are removed only after
   their destination copy is durable.
6. Emptied planned source directories are removed bottom-up. `SRC` itself and
   directories that appeared after planning stay.
7. The journal is deleted after complete success.

Diagnostics and prompts go to stderr; plans and results go to stdout.

Exit statuses are:

- `0`: success, a clean dry run, or an empty source.
- `1`: operational, integrity, journal, source-change, or unexpected filesystem
  failure.
- `2`: validation or conflict failure, a declined confirmation, or a required
  interactive answer that could not be collected.

## Interruption, resume, and revert

The journal lives at `<DST>/.piclab-move/journal.json`, on the destination
filesystem, so losing the source does not take the recovery record with it.
Staging copies live beside it under `.piclab-move/staging/`.

If the process stops during apply, every source or verified copy is still
accounted for. Choose one outcome:

```sh
# Finish the move
piclab move SRC DST --resume

# Undo it and restore the source
piclab move SRC DST --revert
```

`--resume` re-verifies completed entries, finishes staged copies, and continues
from the recorded status. `--revert` restores source entries first, verifies
both copies before deleting either, recreates missing source parents, and
removes only destination directories that this run created and that are now
empty.

A recovery lock prevents two processes from recovering the same destination at
the same time. A lock left by a dead local process is replaced automatically.

## Safety rules

- A conflicting file name always blocks the entire run.
- Existing destination files are never overwritten.
- A source entry that changed after planning is detected before it is moved.
- Same-filesystem entries move with one atomic `os.replace`.
- Cross-device copies are written to a temporary file, fsynced, verified, and
  only then renamed to their final name.
- Symlinks are moved as symlinks; their targets are never followed.
- Hard-link sets and special files are rejected rather than silently altered.
- The source and destination may not be the same directory, nested inside one
  another, or a filesystem root.
- Merged destination directories must all be on the destination's filesystem.

## Code map

| Source file | Role |
| --- | --- |
| `src/piclab/cli.py` | Top-level `piclab` parser and subcommand dispatch. |
| `src/piclab/cliui.py` | Shared color resolution, pager output, and JSON error rendering. |
| `src/piclab/move/__init__.py` | Move package marker. |
| `src/piclab/move/cli.py` | `move` subcommand parser, validation, exit codes, and dispatch. |
| `src/piclab/move/models.py` | Entry, issue, option, plan, result, and collision-key models. |
| `src/piclab/move/errors.py` | Move error hierarchy. |
| `src/piclab/move/fsops.py` | Device lookup, hashing, verified copies, metadata, atomic renames, fsync, and directory removal. |
| `src/piclab/move/discovery.py` | Read-only source scan, conflict matrix, hard-link and space checks, and plan construction. |
| `src/piclab/move/journal.py` | Journal schema, atomic journal writes, staging paths, and recovery lock. |
| `src/piclab/move/executor.py` | Staging, commit, crash reconciliation, source pruning, resume, and revert. |
| `src/piclab/move/prompts.py` | Final apply confirmation. |
| `src/piclab/move/ui.py` | Text plans, JSON plans, and result rendering. |

## Limitations

- `SRC` and `DST` must both be existing local directories. Remote filesystems
  work only as far as their rename and `fsync` semantics allow.
- Existing destination files are never merged or renamed; resolve conflicts
  outside the tool and rerun.
- Hard-link sets are rejected rather than preserved.
- ACLs and macOS resource forks are best-effort extended attributes, not a
  guarantee.
- Planning and execution are sequential and in memory.

## Related documents

- [Move specification](specification.md)
- [Move test plan](test-plan.md)
- [Merge move decision](../decisions/0008-move-merge-atomicity.md)
- [Media organizer overview](../organize/index.md)
- [Architecture decisions](../decisions/index.md)
