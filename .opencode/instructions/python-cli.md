# Python and command-line application conventions

Follow the codebase's established design and the Python version declared in `pyproject.toml`. These are defaults, not a mandate to restructure an existing project.

## Structure and boundaries

- Prefer a `src/<package>/` layout with tests in `tests/` for a new or actively reorganized package. Do not migrate an existing layout as part of an unrelated task.
- Keep the CLI boundary thin: parse arguments, validate command-level options, call application logic, translate expected failures into a useful message and exit status.
- Keep reusable application behavior in importable functions/classes rather than burying it in argument-parser callbacks or module-level script code.
- Separate concerns when doing so clarifies ownership; avoid creating a layer, interface, manager, or abstraction that has only one trivial caller and no real extension point.
- Keep imports acyclic and avoid import-time side effects such as parsing arguments, reading user files, contacting services, or configuring global logging.
- Keep one-off scratch or reference scripts out of the importable package; store them in the git-ignored `.opencode/work/` directory.

## Python style and typing

- Follow Ruff's configured formatter and lint rules. Do not manually fight the formatter or disable a rule globally to accommodate one line.
- Add precise type annotations to public functions and nontrivial internal APIs. Keep annotations compatible with the declared minimum Python version.
- Prefer concrete types and narrow unions. Use `Any`, `cast`, `type: ignore`, and broad protocols only when justified; make any suppression as narrow as possible and explain non-obvious cases.
- Avoid untyped public APIs and unbounded propagation of `Any`. Do not silence basedpyright by adding blanket ignores or weakening the project's type-check settings.
- Prefer simple data structures and standard-library types. Introduce a dataclass, enum, protocol, or generic abstraction when it makes invariants or contracts clearer, not merely to add formality.
- Use context managers for resources and explicit encodings for text files. Avoid mutable default arguments and hidden mutable module state.

## CLI behavior

- Preserve established command names, option names, defaults, output formats, and exit codes unless the request calls for a breaking change.
- Make `--help` accurate and useful. Document defaults, accepted values, and interactions between options.
- Send normal command output to stdout and diagnostics/errors to stderr, unless the existing CLI contract intentionally differs.
- Use stable, meaningful non-zero exit statuses for failures. Do not report success after partial failure.
- Validate inputs at the boundary and provide actionable messages that identify the problem without leaking secrets or unnecessary internal tracebacks.
- Keep machine-readable output stable when the CLI offers JSON or another structured format. Do not mix progress messages into structured stdout.
- Keep interactive prompts optional where practical; support non-interactive use through explicit arguments or documented defaults.

## Errors and logging

- Raise or return specific, meaningful errors. Catch exceptions at boundaries where they can be translated, recovered from, or enriched with context.
- Do not use `except Exception` as routine control flow, silently swallow errors, or use assertions for validation of user input.
- Preserve exception causes with `raise ... from ...` when wrapping an error.
- Use the standard `logging` module for diagnostics. Avoid configuring global logging at import time; configure it from the CLI entry point if needed.
- Never log passwords, tokens, secret environment variables, or sensitive file contents.

## Filesystem and subprocesses

- Use `pathlib.Path` for path manipulation and make relative-path/current-working-directory behavior explicit.
- Avoid changing the process working directory in reusable library code. Resolve paths deliberately at the CLI boundary when appropriate.
- Do not overwrite user data unexpectedly. Use explicit overwrite options, safe temporary files, or atomic replacement when appropriate; preserve permissions/metadata when the task requires it.
- Use `subprocess.run` with an argument list rather than a shell command string. Set timeouts where a process could hang, check return codes, and handle expected failures explicitly.
- Never interpolate untrusted input into a shell command. Do not run shell commands when a direct Python API or argument-list invocation is sufficient.
- Clean up only temporary files/directories created by the current operation. Do not delete unknown files as incidental cleanup.

## Dependencies

- Prefer the standard library and dependencies already declared in the project.
- Add runtime dependencies only when required by product behavior; add developer tools to the appropriate development dependency group.
- Use `uv add`, `uv add --dev` (or the project's established group), and `uv remove`. Review the resulting metadata and lockfile; never hand-edit `uv.lock`.
- Do not add a dependency solely to avoid a small amount of straightforward, maintainable code.
