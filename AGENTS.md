# Repository instructions

This repository is a Python project managed with **uv**. It contains the `piclab.digikam` library and a console-script entry point (`piclab`) that is currently a placeholder. Use these instructions when making changes anywhere in the repository.

## Establish the project facts first

Before changing code, inspect the repository rather than assuming its shape:

- Read `pyproject.toml` for the supported Python version, package metadata, console-script entry points, dependencies, and pytest/basedpyright/Ruff configuration.
- Read `README.md` and any relevant contributor or architecture documentation.
- Inspect the existing source and test layout. Prefer the repository's established conventions over imposing a new structure.
- Treat `uv.lock` as generated dependency-resolution state. Do not hand-edit it.

The examples in this file assume a conventional `src/` layout and a committed `uv.lock`. Adjust commands to the actual project configuration when it differs; do not invent package names, entry points, or scripts.

## Working rules

- Make the smallest coherent change that satisfies the request. Avoid unrelated refactors, formatting churn, and speculative abstractions.
- Preserve existing user changes. Inspect `git status` and the current diff before editing; never reset, clean, or overwrite work you did not create.
- Keep behavior, interfaces, and dependencies compatible unless the task explicitly requires a change.
- Prefer the standard library and existing dependencies. Manage dependency changes with `uv add` / `uv remove`, not `pip`; update and validate `uv.lock` through uv.
- Add or update tests for behavior changes and update user-facing documentation when behavior, options, output, or installation changes.
- Do not commit, push, publish, deploy, or perform destructive operations unless explicitly asked.
- Never put credentials, tokens, private data, or machine-specific paths in source code, tests, plans, logs, or documentation.

## Standard commands

For a repository with a current, committed `uv.lock`:

```bash
uv sync --locked
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked basedpyright
```

Use the exact paths, pytest options, basedpyright configuration, Ruff settings, and project scripts defined by the repository. If the project does not commit a lockfile yet, use its documented setup procedure rather than blindly requiring `--locked`.

For a CLI smoke test, find the actual console script in `[project.scripts]` in `pyproject.toml` and run its documented invocation. If it defines options, exercise its `--help` output plus the changed command or option. Do not guess the executable name.

## Detailed guidance

`opencode.jsonc` loads the following project instructions in addition to this file:

- `.opencode/instructions/contribution.md` — safe, incremental change workflow.
- `.opencode/instructions/task-management.md` — issue tracking and temporary plans.
- `.opencode/instructions/verification.md` — test strategy and verification reporting.
- `.opencode/instructions/python-cli.md` — Python, CLI, typing, filesystem, and subprocess conventions.
- `.opencode/instructions/documentation.md` — durable documentation, generated content, and ADRs.

Templates are in `.opencode/templates/`. They are references to use when needed, not documents to copy into every task.

## Completion report

When finishing a task, report:

1. What changed and why, with the important files or interfaces named.
2. The verification commands actually run and whether they passed.
3. Any checks not run, failures, environment limitations, or remaining risks.

Do not claim a check passed unless it was run successfully. Do not hide unrelated pre-existing failures; distinguish them from failures introduced by the change.
