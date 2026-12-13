# Move test plan

The move suite verifies planning, conflict detection, execution, recovery,
rendering, and the CLI contract. Tests use `tmp_path` only; they never touch a
real library or an external disk.

## Objectives

- Prove that a blocked plan changes neither source nor destination.
- Cover every conflict category and the merge/new-directory matrix.
- Exercise same-device atomic renames and cross-device copy-verify-delete.
- Verify symlink preservation, metadata application, and source pruning.
- Inject failures at prepare and commit boundaries and prove no data is lost.
- Prove that `--resume` completes and `--revert` restores a partial run.
- Keep the text and JSON contracts, exit codes, and stream routing stable.
- Keep documentation links, reachability, and source docstrings valid.

## Test levels

```mermaid
flowchart TB
    Discovery[Discovery tests<br/>tmp_path planning]
    Execution[Execution tests<br/>journal, staging, recovery]
    CLI[CLI tests<br/>in-process main and captured streams]
    Guard[Documentation guard<br/>links, reachability, docstrings]

    Discovery --> Execution --> CLI
    Guard --> Discovery
```

### Discovery

`tests/move/test_discovery.py` covers:

- Ready plans, deterministic entry order, merge and new-directory lists.
- Empty sources.
- File conflicts, directory/file collisions in both directions.
- Name collisions from case folding and Unicode normalization.
- Hard-link sets.
- Special files when the platform supports FIFOs.
- Identical, nested, and filesystem-root overlap rejection.
- Missing source and destination roots.
- Existing move and organizer state.
- Cross-device byte accounting.
- Insufficient space with `--reserve-bytes`.
- Merged destination directories on another filesystem.
- Symlinks recorded as leaves without following their targets.

### Execution

`tests/move/test_executor.py` covers:

- Same-device merges, directory creation, source pruning, and preservation of
  directory permissions.
- Cross-device copies, byte counts, and source removal in hash and size
  verification modes.
- Unplanned source directories that appear mid-run are left untouched.
- Symlink and metadata preservation across devices.
- Blocked plans refusing to execute.
- A pre-existing `.piclab-move` directory blocking a fresh run.
- Prepare failure from a simulated source disconnect: source and destination
  snapshots are unchanged, the journal survives, and revert cleans up.
- A staged run that resumes to completion.
- A staged run that reverts without touching the source.
- Partial commit resume and revert under both same-device and cross-device
  settings.
- Missing staged copies reported as integrity errors.
- Source changes and destination paths appearing after planning.
- Missing journals, mismatched sources, and empty sources.

Failure injection replaces `piclab.move.executor._commit_entry` with a wrapper
that raises `ExecutionError` after a chosen number of successful commits.
Cross-device tests replace `piclab.move.fsops.device_of`, so planning and
execution agree that the destination is on another device while the real
filesystem stays local.

### CLI

`tests/move/test_cli.py` covers:

- `move --help`.
- JSON plans that change nothing and report entries and options.
- JSON conflict plans with exit status `2`.
- Dry runs and `--yes` applies.
- Interactive confirmation with an accepting answer.
- Non-interactive runs requiring `--yes`.
- `--json` never prompting.
- Missing-journal resume errors in text and JSON.
- `--dry-run` rejected with recovery options.
- Negative `--reserve-bytes` validation.
- Revert after an injected interruption.
- `--verify size` propagation.

Streams, exit statuses, and file snapshots are asserted from `capsys` and
`tmp_path`. No test depends on the developer's home directory, a real external
disk, or execution order.

## Helpers

`tests/move/helpers.py` provides:

- `write_file(root, relative, data)` for deterministic setup.
- `snapshot(root)` for comparing visible tree content, with the
  `.piclab-move` state directory excluded.
- `force_cross_device(monkeypatch, destination)` for the cross-device matrix.

## Manual smoke checks

Not part of pytest, but useful before release:

```sh
uv run piclab move --help
uv run piclab move SRC DST --dry-run
uv run piclab move SRC DST --json
uv run piclab move SRC DST --yes
```

A real cross-device run should be tried with disposable data on two mounted
filesystems, then repeated with the process interrupted to verify `--resume`
and `--revert`.

## Coverage gaps

- No automated physical disconnect test; the failure is injected at the copy
  boundary instead.
- Extended attributes and ACL preservation are best-effort and not asserted on
  filesystems that do not support them.
- No performance or very large tree test.
