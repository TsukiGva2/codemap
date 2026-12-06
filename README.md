# BaseAI-Python

A Python 3.13 repository template for AI-assisted development: an AI agent writes the code, automated checks catch the mechanical mistakes, and an AI reviewer comments on what the checks cannot judge.

## What's included

- **`AGENTS.md`**: the rules coding agents follow (scope, error handling, typing, logging, tests, secrets). `CLAUDE.md` points to it.
- **Python 3.13 + `uv`**: pinned via `.python-version` with locked dependencies in `pyproject.toml` and `uv.lock`, using a `src/base_ai/` package layout.
- **`make check`**: the single command that must pass before a change is done:
  - `uv lock --check` to ensure `uv.lock` is in sync with `pyproject.toml`;
  - `ruff format --check` and `ruff check` with a maximally strict `ALL` config (bans `print()`, root `logging.*` calls, dynamic log messages, bare `except`, blanket `# noqa` / `# type: ignore` suppressions; enforces Google docstrings, import sorting, security rules, and complexity limits);
  - `mypy --strict` and `basedpyright` (`strict` + exhaustiveness checks) for static type safety;
  - `deptry` to catch missing, unused, transitive, or misplaced Python dependencies;
  - `pytest` with branch coverage (`>= 90%`), `--strict-markers`, `--strict-config`, and warnings treated as errors;
  - `make check-tests`: fails if a changed Python module under `src/` has no matching test file under `tests/`;
  - `gitleaks` over the whole git history.
- **Structured logging** (`base_ai.structured_log`): injected stdlib `logging.Logger` instances with JSON output in production, readable text output locally, and `snake_case` `extra` field validation.
- **Pre-commit hook**: `gitleaks` on staged changes (`make hooks`).
- **CI** (`.github/workflows/ci.yml`): sets up `uv`, Python 3.13, locked dependencies, and `gitleaks`, then runs `make check` on every push to `main` and every pull request.
- **PR-Agent review** (`.github/workflows/pr-agent.yml`): an AI reviewer (Kimi K2.6 via OpenRouter) that describes each pull request and reviews only what the linters cannot catch: logic bugs, missing tests, security design, and naming.

## Start a new project

1. Create a repository from this template (**Use this template** on GitHub, or `gh repo create <name> --template TsukiGva2/BaseAI-Python`).
2. Install [`uv`](https://docs.astral.sh/uv/) and [`gitleaks`](https://github.com/gitleaks/gitleaks).
3. Rename the package (`src/base_ai` → `src/<name>`), lock dependencies, enable hooks and sync:
   ```bash
   make init NAME=my_project
   ```
4. To enable AI review, add an `OPENROUTER_API_KEY` repository secret.
5. Run the full verification suite:
   ```bash
   make check
   ```

## Common commands

- `make check` — run all lockfile, formatting, linting, typing, dependency, test, coverage, and secret checks.
- `make format` — format all Python files with `ruff format`.
- `make test` — run the `pytest` unit test suite with branch coverage.
- `make sync` — sync `.venv` from `uv.lock`.
- `make hooks` — configure git to use `.githooks/pre-commit`.
