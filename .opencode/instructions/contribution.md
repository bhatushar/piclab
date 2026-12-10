# Change contribution workflow

Follow this workflow for implementation, bug fixes, refactors, and documentation changes. Keep it proportional to the task: a one-line fix does not need a formal plan.

## 1. Inspect before editing

- Confirm the repository root and inspect `git status --short` and the current diff.
- Read the relevant source, tests, `pyproject.toml`, and nearby documentation.
- Identify existing patterns, public interfaces, supported Python versions, and applicable test/lint/type-check commands.
- Treat uncommitted work as user-owned unless it is clearly part of the current task. Do not discard or rewrite it.

## 2. Define the smallest useful change

- Restate the intended behavior internally and identify observable acceptance criteria.
- Check edge cases and compatibility implications, especially for CLI arguments, exit status, output streams, file formats, and existing scripts.
- For multi-step or cross-cutting work, follow `task-management.md` and create a temporary plan only when it adds coordination value.
- Ask a focused question only when a decision materially blocks safe progress. Otherwise choose the least surprising option consistent with the existing code and state the assumption in the final report.

## 3. Implement incrementally

- Make focused edits that preserve the current architecture and naming conventions.
- Keep changes localized. Separate mechanical refactors from behavior changes where practical.
- Add tests with the implementation, not as an afterthought.
- Update help text, examples, README/user documentation, or operational guidance when the user-visible behavior changes.
- Do not silently add dependencies, change supported Python versions, introduce a new framework, or broaden the task.
- Do not weaken tests, typing, lint rules, or validation merely to make a check pass. Any justified exception must be narrow and explained in code or project documentation.

## 4. Review and verify

- Inspect the final diff, including untracked files, before declaring completion.
- Run focused tests first, then the relevant full verification set from `verification.md`.
- Check that no secrets, local paths, debug output, accidental data files, or unrelated formatting changes were introduced.
- Verify CLI help and representative success/error paths when the CLI surface changes.

## 5. Finish cleanly

- Update or remove temporary task plans according to `task-management.md`.
- Keep only durable documentation and intentional source/test/config changes.
- Do not create a commit, push a branch, publish a package, or deploy unless explicitly requested.
- Provide a completion report with the change summary, tests/checks run, and any remaining limitations.

## Safety boundaries

Never run destructive commands such as `git reset --hard`, `git clean`, recursive deletion, or bulk file rewrites unless the user explicitly requested that operation and its target is clear. Never modify files outside the repository or user-designated paths as an incidental part of a task. Before running a command that may overwrite data, inspect its target and prefer a temporary directory or backup.
