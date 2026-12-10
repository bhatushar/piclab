# Verification and test strategy

Verification must be evidence-based and proportional to the risk of the change.

## Standard verification commands

Assuming the project has a committed, current `uv.lock`, a conventional `src/` package layout, and the tools configured in `pyproject.toml`:

```bash
# Reproduce the locked development environment
uv sync --locked

# Tests
uv run --locked pytest

# Lint and formatting checks
uv run --locked ruff check .
uv run --locked ruff format --check .

# Static type checking
uv run --locked basedpyright
```

Use repository-defined aliases, targets, options, and scripts when they exist. If basedpyright is configured with a different include path or execution environment, use that configuration. If tests are intentionally included in the basedpyright check, include them. Do not add new tool configuration or a coverage threshold just to match this template.

For a focused change, run the smallest relevant test first, for example:

```bash
uv run --locked pytest tests/path/to/test_module.py -q
```

Then run the broader checks required by the risk and scope of the change. A full suite is expected for changes to shared behavior, CLI parsing, filesystem operations, serialization, dependency configuration, or package entry points, unless the environment prevents it.

## Test design

- Test observable behavior and public contracts rather than private implementation details.
- Add regression coverage for each fixed bug where practical.
- Cover normal inputs, boundary cases, invalid input, and failure behavior relevant to the change.
- For CLI behavior, verify arguments/options, exit codes, stdout versus stderr, and useful error messages. Exercise the installed console entry point when packaging or entry-point behavior matters.
- Use pytest fixtures for reusable setup, `tmp_path` for filesystem tests, `monkeypatch` for environment/current-directory/time or dependency substitution, and `capsys`/`capfd` for output assertions where appropriate.
- Keep tests deterministic and independent. Avoid dependence on network services, a developer's home directory, real credentials, machine-specific paths, or execution order.
- Prefer small fakes or focused mocks at external boundaries. Do not mock the behavior that the test is intended to verify.
- Parameterize cases when inputs share the same behavioral contract. Avoid giant fixtures and excessive fixture indirection.
- Use explicit markers for slow, integration, or environment-dependent tests only when the project already defines or needs that distinction.

## Dependency and environment checks

- Use `uv` to manage the environment and invoke project tools. Do not install project tooling globally or use `pip` as a shortcut.
- When dependencies change, use the appropriate `uv add` / `uv remove` command, review `pyproject.toml` and `uv.lock`, and verify a locked sync.
- Do not silently regenerate or relax a lockfile to hide a dependency inconsistency. Explain intentional lockfile changes.
- Do not use `--frozen` as a substitute for a correct lockfile during normal verification; it deliberately skips lockfile freshness checks.

## CLI smoke tests

When the CLI interface changes, read `[project.scripts]` in `pyproject.toml` and run the actual command. If it defines options, exercise `--help` and the changed option, for example:

```bash
uv run --locked <actual-console-script> --help
```

If the entry point is still a placeholder without options, run its documented invocation instead. Also exercise the changed subcommand or option with a safe temporary input. Include at least one representative failure path when error handling or validation changes. Never invent `<actual-console-script>`; replace it with the declared entry point.

## Reporting results

Report each relevant command and its actual result. Separate:

- checks that passed;
- checks that failed, including concise failure context;
- checks not run, with the reason;
- pre-existing failures from regressions introduced by the current change, when that distinction can be established.

Do not claim that formatting, linting, typing, tests, builds, or smoke tests passed unless they were run successfully. A successful focused test is not evidence that the full suite passed.
