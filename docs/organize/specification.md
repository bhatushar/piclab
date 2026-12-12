# Organizer specification

This page is the authoritative behaviour reference for `piclab organize`. The
[overview](index.md) covers usage and the code map; this page defines the rules
the implementation must follow.

The organizer is deterministic: the same workspace, database, and interactive
choices always produce the same plan. It never reads media or XMP contents for
metadata and never writes to the digiKam database.

## Workspace contract

- `ROOT` must exist and be a directory. The CLI resolves it to an absolute path.
- Outputs are always `<root>/library` and `<root>/collection`; they are created
  only when a plan is applied.
- A root named `library` or `collection` is valid. It simply produces
  `library/library`, `library/collection`, or the corresponding pair.
- Output roots and the journal directory `<root>/.piclab-organize` are excluded
  from discovery by absolute path, not by directory name.
- `ROOT` is assumed to be one local filesystem. Cross-device moves are reported
  as an error rather than emulated.

## Discovery

Discovery walks `ROOT` recursively without following symbolic links. It skips:

- hidden files and directories, including `.DS_Store`;
- symbolic links to files or directories;
- the two output roots and the journal directory.

Files are classified from their names only. The extension constants live in
`src/piclab/organize/models.py`; classification lives in
`src/piclab/organize/discovery.py`.

| Order | Role | Rule |
| --- | --- | --- |
| 1 | `EDIT_EXPORT` | A non-sidecar filename whose stem ends with `.greycard`, for example `IMG_1.greycard.jpg`. The source stem is the part before the marker. |
| 2 | `XMP` | Extension `.xmp`. If the preceding filename segment is a known media extension, it is recorded as the paired extension and removed from the source stem. |
| 3 | `GCD` | Extension `.gcd`, with the same paired-extension rule. |
| 4 | `RAW` | A recognized raw extension such as `.arw`, `.cr3`, `.dng`, `.nef`, `.raf`, or `.rw2`. |
| 5 | Media candidate | Any other recognized image or video extension. |

Anything else is an unknown file and is reported but left untouched. A file
without an extension is unknown. Discovery never reads file contents.

### Extension handling

- Raw extensions are recognized case-insensitively and keep their original case
  in the final name.
- Standard media extensions are recognized case-insensitively and are
  lower-cased in the final name.
- A sidecar's paired extension is preserved in its original case while being
  classified. It is lower-cased in the final name unless it is a raw extension.
- Generic sidecars such as `IMG_1.xmp` and `IMG_1.gcd` have no paired extension.

## Asset units

Files are grouped by `(parent directory, casefolded source stem)`, so files that
differ only by case belong to the same unit. Members are sorted by role priority
(`EDIT_EXPORT`, `CAM_EXPORT`, `STANDARD_MEDIA`, `RAW`, `XMP`, `GCD`) and then by
filename.

After grouping:

- A media candidate becomes `CAM_EXPORT` when the unit also contains a raw file,
  a GCD sidecar, an edit export, another media candidate, or an existing camera
  export.
- XMP does not promote a media peer: a standalone media file with only an XMP
  sidecar remains `STANDARD_MEDIA`.
- A unit with only sidecars and no media is an orphan unit.
- Two members with the same role, extension, and paired extension in one unit
  are a validation error.
- Units are ordered by parent path, casefolded source stem, and source stem.

## Metadata

Metadata comes exclusively from the digiKam database. The organizer opens the
database read-only through `DigiKamDatabase.from_config()`.

### Album root and path index

- The organizer selects the album root whose resolved path contains `ROOT`,
  preferring an exact-path match over a case-folded match and the most specific
  containing root.
- If no root contains `ROOT`, the run fails and reports the known roots.
- Albums below that root are loaded, and only visible items are indexed.
- Items are indexed by resolved absolute path. Exact matches win. A casefolded
  lookup supports case-insensitive filesystems.
- Two database rows resolving to the same absolute path, or an ambiguous
  casefolded match, are validation errors.
- Duplicate rows for the same path are never resolved by picking one.

### Unit metadata

For every member with a database row:

- **Timestamp:** `creationDate`, then `digitizationDate`, then the `Images`
  modification date, using the existing wall-time semantics.
- **Collection:** any assigned tag whose leaf name is exactly `Collection`.
- **Labels:** tags whose full path has exactly two segments and whose root is
  exactly `Album` or `Event`. The leaf is the label. Album labels take priority
  over Event labels.

The unit timestamp is the common wall-time second across all database-indexed
members. Members disagreeing on that second are a blocking metadata error with a
table of member values. A missing timestamp is also a blocking error.

Collection membership is unit-level: one member with the `Collection` tag makes
the whole unit a collection unit. Labels are unioned across members. Sidecars
without database rows inherit their unit's metadata. A media unit with no
database-indexed member is a blocking error; a sidecar-only unit is an orphan
and resolves to no metadata.

The organizer never compares or parses embedded file metadata. SHA-256 during
execution verifies copied content; it is not a metadata source.

## Names

Every member of a unit shares one canonical stem:

```text
<YYYYMMDD_HHMMSS>[_<xxx>]<role suffix and extension>
```

| Role | Canonical suffix |
| --- | --- |
| `RAW` | `.<RAW_EXT>` with the original raw extension case. |
| `XMP` | `.<paired_ext>.xmp` or `.xmp`. |
| `GCD` | `.<paired_ext>.gcd` or `.gcd`. |
| `EDIT_EXPORT` | `.<ext>` with `.greycard` removed. |
| `CAM_EXPORT` | `.<ext>` |
| `STANDARD_MEDIA` | `.<ext>` |

Labels are sanitized before they become directory names. Whitespace runs and
the characters `<>:"/\|?*` plus control characters become `-`; repeated dashes
collapse; leading and trailing dashes are removed. An empty result, `.`, or `..`
means unlabeled.

### Same-unit collisions

If two members of one unit would land on the same name in the same destination
directory, the member with the primary display role keeps the bare name and the
others receive a marker before the extension:

- `.edit` for an edit export;
- `.cam` for a camera export;
- `.raw` for a raw file;
- `.media` for standard media.

Two members with the same role and suffix in one directory remain a validation
error. Members in different destination directories do not collide.

### Sequences

Units sharing a capture second are grouped. Processing order is timestamp,
source parent, then source stem.

- If a group has more than one unit, every unit in the group receives a
  sequence: `_001`, `_002`, and so on. Bare and sequenced stems are never mixed
  within one second.
- A lone unit keeps the bare stem when no destination name occupies it.
- A lone unit uses the first free sequence when sequenced names already exist.
- A lone unit aborts when an existing destination uses the bare stem or a name
  beginning with the stem and a dot.
- A sequence must be free in every destination directory the unit needs:
  the library day folder, collection `masters/`, and collection `exports/`.
- Existing names are compared with a dot boundary and casefolded on
  case-insensitive filesystems.
- More than 999 units in one capture second is an error.

## Library routing

Every routed unit with media goes to a library day folder:

```text
<root>/library/<YYYY>/<MM>_<MonthName>/<DD>[_<label>]/
```

`MonthName` is the hardcoded English title-case name. All units captured on one
date use one day folder. The folder label is the same-day decision and is
independent of any collection event label.

Day-folder rules:

- A single existing `<DD>` or `<DD>_<label>` folder is reused.
- Two or more existing folders for the same date abort.
- A file occupying the target name aborts.
- Choosing a different label for an existing single folder plans a rename; the
  rename is applied only when the target name is free.
- Distinct incoming labels require one same-day decision. Unlabeled units do
  not compete with a label, so a single label is selected automatically. The
  decision applies to every library copy on that date, including collection
  library copies.
- A single existing folder is reused when no other label competes with its
  label. An unlabeled existing folder is renamed when a single incoming label
  is present.
- Day folders are never merged or overwritten.

## Collection routing

Only units marked as Collection use the collection tree:

```text
<root>/collection/<YYYY>/<event_dir>/masters/
<root>/collection/<YYYY>/<event_dir>/exports/
```

Event directory rules:

- A labeled event reuses the single existing directory whose name starts with
  `<YYYY>-` and ends with `_<label>`, compared case-insensitively.
- Several matching directories require a choice. A non-interactive run fails.
- Without a match, the directory is created from the earliest date for that
  label in the batch and year: `<YYYY>-<MM>-<DD>_<label>`.
- Unlabeled collection units use `<YYYY>_Misc`.
- A target occupied by a file aborts.

### Final export and masters

The final export priority is:

1. `EDIT_EXPORT`;
2. `CAM_EXPORT`;
3. `STANDARD_MEDIA`, only when the unit has no raw, GCD, edit, or camera peer.

More than one candidate at the winning level requires a choice; a
non-interactive run fails. A collection unit with no candidate is a validation
error.

- The final export is copied to the library day folder and moved to
  `exports/`.
- Raw files, GCD sidecars, non-final media, and XMP sidecars that do not follow
  the final export are moved to `masters/`.
- A camera export that is not the final export goes to `masters/`.
- A camera export that is the final export goes to `exports/` and the library,
  not `masters/`.
- Generic XMP follows the final export. A paired XMP follows it when its paired
  extension matches the export, or when no member has that extension.
- An XMP that follows the final export is copied to the library and moved to
  `exports/`; it is not also placed in `masters/`.

### Collection with only standard media and XMP

When a collection unit contains only `STANDARD_MEDIA` and optional XMP:

- the media file is the final export;
- it is copied to the library day folder and moved to `exports/`;
- XMP sidecars are copied to the library day folder and the source copies are
  moved to the same `exports/` directory;
- no `masters/` directory is created;
- canonical names use the media stem and paired or generic XMP suffix.

## Non-collection routing

The display file priority is `EDIT_EXPORT`, then `CAM_EXPORT`, then
`STANDARD_MEDIA`. The display file and its XMP sidecars move to the library day
folder. GCDs are not moved to the library.

- A non-collection unit containing RAW requires a decision: move the RAW and
  matching XMP to the library, or terminate the unit and leave it in place. The
  RAW decision takes precedence over the dual-export decision.
- A non-collection unit with both edit and camera exports requires a decision:
  move both, move only the edit, or terminate.
- A paired XMP moves when its paired extension belongs to the moved media, or
  when no media remains in the unit after the decision.
- A generic XMP moves only when no media remains in the unit after the decision.
- If the user selects a subset, the remaining media files stay in place and are
  reported.
- GCD sidecars whose paired media moved, and sidecars left without remaining
  media, become orphan sidecar candidates.

## Orphan sidecars

Orphan units and sidecars that lose their media are listed before any file
changes. They are never deleted silently:

- the CLI lists every candidate and asks once whether to delete;
- `--keep-orphans` keeps them without prompting;
- a non-interactive run fails rather than assuming deletion;
- deletion happens per unit only after that unit's destinations are in place.

If a non-collection RAW unit is terminated, its files are left in place and no
orphan is created for that unit. If a RAW unit is moved, remaining sidecars that
lose their media join the confirmation list.

## Prompts and non-interactive mode

Before the final plan is rendered, the organizer resolves:

1. multiple unit labels;
2. same-day library-folder labels;
3. ambiguous existing collection event directories;
4. non-collection RAW units;
5. non-collection dual edit/camera units;
6. ambiguous final exports;
7. orphan sidecar deletion;
8. the final apply confirmation.

Choices are numbered and written to stderr. A custom label is sanitized by the
planner. Choosing to terminate a unit stops the run with exit status `2` and
changes no files.

`--yes` skips only the final apply confirmation; it never bypasses ambiguity or
orphan-deletion prompts. `--non-interactive` converts every required prompt into
exit status `2` with a structured conflict report. `--json` implies
non-interactive and writes only JSON to stdout; without `--resume` it renders a
plan and does not apply it. `--resume` cannot be combined with `--dry-run`.

## Execution and journal

Applying a plan happens in this order:

1. Apply any planned day-folder renames.
2. Create the output roots and `<root>/.piclab-organize`.
3. Write the initial journal atomically with source sizes and a plan hash.
4. For each unit in deterministic order:
   - recheck source existence and size;
   - create destination directories;
   - move a file with a single destination using `os.replace`;
   - for a file needed in the library and collection, copy it to a temporary
     file in the destination directory, fsync it, verify size and SHA-256,
     rename it atomically into the library, then move the original into the
     collection destination;
   - place masters and exports;
   - after the unit's destinations are in place, delete its confirmed orphan
     sidecars;
   - update the journal atomically.
5. Remove empty source directories bottom-up, excluding `ROOT`, the output
   roots, and the journal directory.
6. Report directories that still contain files.
7. Delete the journal and its directory after complete success.

Destinations are never overwritten. An existing destination that a resumable
run cannot recognize as its own completed action is a conflict. A cross-device
move or directory rename raises an explicit error; there is no copy-delete
fallback.

On failure or `KeyboardInterrupt`, the journal and source files are kept, the
current temporary file is removed, and the run exits `1`. Planned directory
renames happen before the journal is created, so a failed rename leaves no
journal and a fresh run can re-resolve the day folders.

The journal at `<root>/.piclab-organize/journal.json` records:

- the journal schema version;
- root, configuration source, and database path for diagnostics;
- the plan hash and relevant options;
- per-unit source paths and sizes, destination actions, statuses, and recorded
  copy hashes;
- creation and update timestamps.

The journal is written with a temporary file and `os.replace`. `--resume`
reopens the recorded actions directly, so it still works after some sources have
moved. It validates the journal schema and workspace root. A missing or invalid
journal is an error. A successful run removes the journal.

## Errors and exit status

Preflight collects as many issues as practical. A missing root or an unreadable
database fails immediately.

- Exit `0`: success, a clean dry run, or a JSON plan.
- Exit `1`: runtime, integrity, journal, or unsupported-filesystem failure.
- Exit `2`: validation failure, unresolved interaction, or user termination.

The error hierarchy lives in `src/piclab/organize/errors.py`. Validation and
interaction errors are reported as conflicts; runtime and integrity errors are
reported as operational failures.

## Invariants

- The plan is read-only; only the executor mutates the filesystem.
- Every member of a unit shares one timestamp stem.
- All units sharing a capture second are sequenced together.
- Unknown and hidden files are never moved.
- A destination is never overwritten.
- No file is deleted unless it is a confirmed orphan sidecar.
- The digiKam database is never written.
