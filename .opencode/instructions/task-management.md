# Task tracking and implementation plans

## Source of truth

- Use the project's existing issue tracker, pull request, or task system as the canonical backlog and status record.
- Do not create a parallel `TODO.md`, `TASKS.md`, or agent-maintained backlog when an authoritative tracker already exists.
- Do not copy an entire issue into the repository. Record only the implementation details needed to coordinate or resume the work.
- If no tracker exists, follow the repository's documented convention. Do not invent a new permanent tracking system without user agreement.

## When to create a plan

Do not create a plan file for a simple, bounded change that can be completed in one short pass.

Create a plan when the work is meaningfully multi-step, spans several components, has dependencies or material risks, needs staged verification, or may be handed off between sessions or contributors.

For such work:

1. Create `.opencode/work/<issue-id>-<short-slug>.md` (or a short descriptive name when there is no issue ID).
2. Start from `.opencode/templates/task-plan.md`.
3. Include a link or identifier for the canonical issue when one exists.
4. Write observable acceptance criteria and explicit non-goals.
5. Break the work into small steps and record verification commands/results.
6. Update status and checkboxes at meaningful milestones, especially when blocked or when the approach changes.

Keep plans concise. They are coordination aids, not transcripts of reasoning or daily activity logs. Record decisions and evidence, not every command or thought.

## Plan lifecycle

Use only these status values: `planned`, `in-progress`, `blocked`, and `completed`.

- `planned`: scope and acceptance criteria are clear; implementation has not started.
- `in-progress`: active work is underway.
- `blocked`: progress depends on an unresolved external input or blocker; state exactly what is needed.
- `completed`: all acceptance criteria are met and required verification has been run. If a check is not applicable or could not run, record that explicitly rather than implying it passed.

At completion, update the associated issue or review with the outcome. Remove a temporary plan when it has no continuing value. Retain or commit it only when it is a durable design/rollout plan, requested handoff artifact, or useful project record. Do not automatically archive every completed task.

## Progress integrity

- Never mark a step complete before its work and required verification are complete.
- Distinguish implemented, tested, reviewed, and released; they are not synonyms.
- Record changed scope, rejected approaches that matter, open questions, and follow-up work in the issue or plan.
- Do not turn speculative ideas into committed TODO items. A follow-up should have a concrete reason and an owner or tracking destination when available.
