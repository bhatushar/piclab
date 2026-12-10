# Documentation and agent-generated files

Documentation is part of the product when it explains behavior, setup, operation, or maintenance. Keep durable documentation accurate and keep temporary agent artifacts out of the permanent documentation set.

## Where content belongs

- `README.md`: concise project purpose, installation/setup, common usage, and links to deeper documentation.
- `docs/`: user guides, reference material, architecture overviews, operational instructions, and contributor documentation.
- `docs/decisions/`: durable architecture or technical decisions using the ADR template. Register each new ADR in `docs/README.md`; the documentation guard requires every document under `docs/` to be reachable from that index.
- `.opencode/work/`: temporary task plans, handoff notes, and reference scripts. Keep this directory ignored in `.gitignore`.
- `.opencode/templates/`: reusable templates; do not create a new template for a one-off document.
- `AGENTS.md` and `.opencode/instructions/`: agent behavior and repository workflow rules, not a second README or a dumping ground for design notes.

Respect existing project conventions if these paths already have established meanings.

## What to create or update

- Update existing documentation in place when it remains the right home for the information.
- Add documentation when a change affects installation, CLI options, observable behavior, supported inputs/outputs, configuration, troubleshooting, or maintenance procedures.
- Prefer a focused addition to the relevant guide over a large new document.
- Keep examples executable or clearly label them as illustrative. Verify commands, paths, option names, and defaults against the current code/configuration.
- Do not duplicate facts already authoritative in `pyproject.toml`, source code, generated help, or another document unless the duplication is necessary for usability; when duplicating, identify the source of truth.

## Agent-generated content policy

- Do not create unsolicited `analysis.md`, `research.md`, `summary.md`, `notes.md`, `TODO.md`, `TASKS.md`, or status dashboards in the repository.
- Keep ephemeral investigation notes and multi-step task plans in `.opencode/work/`; do not commit them by default.
- Keep only documents that have durable value to users or maintainers, were requested, or provide an intentional handoff/decision record.
- Do not turn conversational reasoning, raw tool output, copied logs, or speculative possibilities into project documentation.
- Do not claim behavior is implemented, supported, secure, tested, or released unless the repository or verification evidence supports that statement.

## Generated documentation and artifacts

- Never hand-edit a file that is clearly generated. Find and update its source, template, or generator, then regenerate using the documented command.
- Generated files should identify their generator/source and regeneration command when practical.
- Do not add generated API reference, coverage output, build output, caches, or temporary exports to version control unless the repository explicitly tracks them.
- Avoid introducing a generation tool or documentation framework unless it is required by the task.

## Architecture decision records

Create an ADR only for a consequential decision that is likely to matter to future maintainers, such as a dependency/platform choice, a major boundary change, a data format, or an operational trade-off. Do not create ADRs for routine implementation details.

Use `.opencode/templates/adr.md`. Number records monotonically according to the existing repository convention (for example, `0001-short-title.md`). Record context, the decision, alternatives considered, consequences, and status. Once accepted, amend the ADR with a superseding record rather than silently rewriting history when the decision materially changes.

## Keeping agent guidance maintainable

- Keep root `AGENTS.md` short, stable, and broadly applicable.
- Put detailed, topic-specific guidance in a focused instruction file and load it through `opencode.jsonc` when it should apply to every session.
- Use nested `AGENTS.md` files only when instructions truly differ by directory; avoid duplicating root instructions.
- Remove obsolete or conflicting guidance when project practices change. Prefer a single authoritative rule over several near-duplicates.
