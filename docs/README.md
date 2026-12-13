# piclab documentation

Documentation is organised by subsystem. Each subsystem owns a folder under
`docs/`, so new tools and scripts can be documented without mixing with the
database library.

## Subsystems

| Subsystem | Contents |
| --- | --- |
| [Database library](database/index.md) | Read-only digiKam access: design, usage, configuration, semantics, and tests. |
| [Media organizer](organize/index.md) | `piclab organize`: discovery, metadata resolution, planning, and safe execution. |
| [Move and merge objects](move/index.md) | `piclab move`: merge trees, refuse conflicts, cross-device copies, resume, and revert. |

Future scripts should add their own folder, for example
`docs/scripts/<script-name>/`, and register it in this index.

## Reading paths

### Understand the database library

1. [Database library overview](database/index.md)
2. [Design](database/design.md)
3. [Date-time semantics](database/semantics/date-time.md)
4. [Tag semantics](database/semantics/tags.md)

### Use the database library

1. [Configuration](database/configuration.md)
2. [Usage guide](database/usage.md)

### Test or extend the database library

1. [Test plan](database/test-plan.md)
2. [Design](database/design.md) for architectural constraints

### Use the media organizer

1. [Media organizer overview](organize/index.md)
2. [Organizer specification](organize/specification.md)
3. [Configuration](database/configuration.md) for database settings

### Test or extend the media organizer

1. [Organizer test plan](organize/test-plan.md)
2. [Organizer specification](organize/specification.md)
3. [Architecture decisions](decisions/index.md)

### Move and merge trees

1. [Move overview](move/index.md)
2. [Move specification](move/specification.md)
3. [Move test plan](move/test-plan.md)
4. [Architecture decisions](decisions/index.md)

## Decisions

Architecture decisions that are costly to reverse or that future maintainers
could reasonably question are recorded as ADRs in
[Decisions](decisions/index.md).

## Documentation conventions

- Documentation is grouped by meaning, not by source file.
- Source files are referenced from the document that explains their role.
- Small modules are documented with docstrings and inline comments rather than
  dedicated pages.
- Every page uses a single H1 heading and relative links.
- Diagrams use Mermaid so GitHub renders them directly.
