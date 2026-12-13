# Architecture decisions

This index lists accepted architecture decision records (ADRs) for piclab.
Each record captures a decision that is costly to reverse or that future
maintainers could reasonably question.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-read-only-sqlite-access.md) | Read-only SQLite access through SQLAlchemy Core | accepted |
| [0002](0002-schema-version-policy.md) | Schema version compatibility policy | accepted |
| [0003](0003-wall-time-date-semantics.md) | Wall-time date semantics | accepted |
| [0004](0004-tag-output-shapes-and-filtering.md) | Tag output shapes and internal filtering | accepted |
| [0005](0005-piclab-cli-surface.md) | `piclab` subcommands and guided CLI UX | accepted |
| [0006](0006-organizer-metadata-and-execution.md) | Organizer metadata and execution model | accepted |
| [0007](0007-organizer-asset-roles-and-naming.md) | Organizer asset roles and canonical naming | accepted |
| [0008](0008-move-merge-atomicity.md) | Merge moves with verified cross-device execution | accepted |

Add new records with a monotonically increasing number and register them here.
