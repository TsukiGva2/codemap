# codemap

`codemap` writes one Markdown file for reviewing one source file on GitHub: committed to a repository, put in a gist, or posted as a PR comment. An AI model groups the file into a few named sections of collapsible code blocks, so a reader can review it one block at a time.

## Setup

```bash
uv sync
export OPENROUTER_API_KEY=...   # your OpenRouter key
```

The model is called through [OpenRouter](https://openrouter.ai). `OPENROUTER_API_KEY` is read only when a model call is needed: files with a single statement, files that aren't code (Markdown, JSON, YAML, plain text), files over `--max-lines`, and files already grouped before (see [Caching](#caching)) need no key.

## File view

Show a file as sections of collapsible blocks:

```bash
codemap file.c -o review.md
```

## Patch view

Show the whole new version of a file, grouped the same way, with a pull request's changes as diff lines (GitHub colors them green and red; changed blocks are marked with 🟡):

```bash
# file.c on disk is the base version (a clone on main);
# -R makes the file on disk the diff's old side and the branch its new side
git diff -R feature -- file.c | codemap --patch file.c - -o review.md
codemap --patch file.c changes.diff -o review.md
```

`--patch FILE DIFF`: `FILE` is the base version on disk; `DIFF` is a path to a unified diff, or `-` for stdin. Plain `diff -u` output works too. codemap only reads the diff text: it never runs git, and it never writes to `FILE`. It applies the diff in memory, so any amount of context works (git's default of 3 lines is fine) and the output still shows the entire file.

### Why `git diff -R <branch> -- FILE`

The diff's old side must match the file on disk. `git diff -R feature -- file.c`, run in a checkout of the base branch, diffs the branch against the working tree itself, with `-R` reversing it so the file on disk is the old side. Its old side is exactly what is on disk, so every hunk applies at its stated line.

### Diffs made some other way

A diff made against a different version of the base (for example `git diff main...feature` when your checkout of `main` is older or newer) may have hunks that no longer sit at their stated lines. codemap then looks outward from each hunk's stated line for the nearest place its lines match exactly, as GNU `patch` does with an offset, and reports on stderr how many hunks applied at an offset. There is no fuzzy matching: if a hunk's lines appear nowhere, codemap stops with a message naming the hunk and suggesting `git diff -R <branch> -- FILE`.

## On a pull request: `/codemap path/to/file`

This repository is also a GitHub Action. Add this workflow to a repository, add an `OPENROUTER_API_KEY` repository secret, and comment `/codemap path/to/file` on a pull request: the review is posted back as a comment.

```yaml
# .github/workflows/codemap.yml
name: codemap

on:
  issue_comment:
    types: [created]

jobs:
  review:
    # The action also checks write access; this skips starting a runner for anyone else.
    if: >-
      github.event.issue.pull_request &&
      startsWith(github.event.comment.body, '/codemap') &&
      contains(fromJSON('["OWNER", "MEMBER", "COLLABORATOR"]'), github.event.comment.author_association)
    runs-on: ubuntu-latest
    timeout-minutes: 10
    # One review at a time per pull request; later comments wait instead of running in parallel.
    concurrency:
      group: codemap-${{ github.event.issue.number }}
      cancel-in-progress: false
    permissions:
      contents: read
      issues: write
      pull-requests: write
    steps:
      - uses: TsukiGva2/codemap@v1
        with:
          openrouter-api-key: ${{ secrets.OPENROUTER_API_KEY }}
          # model: anthropic/claude-haiku-5.5
```

How it works: the action checks out the pull request's merge base with its base branch, so the file on disk is exactly the diff's old side, then runs `git diff -R <pull request head> -- FILE | codemap --patch FILE -`. A file the pull request does not change is shown in the file view.

Safety:
- Only people with write access to the repository can trigger it; other comments are ignored, so strangers cannot spend your OpenRouter credit. The workflow's `author_association` condition also skips starting a runner for them.
- One review runs at a time per pull request; repeated comments queue, and a run stops after 10 minutes.
- The path must be relative and stay inside the repository: absolute paths, `..` and names starting with `-` are refused.
- The pull request's code is only diffed, never run. codemap itself comes from the action, not from the pull request.
- Comment text reaches the shell only through environment variables.

A review over GitHub's comment limit is uploaded as the `codemap-review` artifact instead, with a comment linking to the run. If the review cannot be built, a comment links to the run log.

## Options

| Option | Meaning |
|---|---|
| `-o PATH` | Output path; `-o -` writes to stdout. Default: `FILE.codemap.md`. |
| `--title TEXT` | An italic line at the top, e.g. the branch name. |
| `--model ID` | OpenRouter model id. Default: `anthropic/claude-haiku-5.5`. |
| `--max-lines N` | Files longer than this are shown as one block without a model call. Default: 3000. |
| `--regroup` | Ignore the cache and ask the model again. |

## Caching

A validated grouping is cached in `~/.cache/codemap/specs/<sha256 of content>.json`, so building the same content again makes no model call.

Splitting non-Python files into statements uses tree-sitter grammars from `tree-sitter-language-pack`, which downloads each language's grammar the first time it is needed and caches it in `~/.cache/tree-sitter-language-pack/`. That first run for a language needs network access.

## GitHub comment size

A GitHub comment holds at most 65,536 characters. When the output is longer, codemap still writes it and prints a warning on stderr: committing the file or putting it in a gist works at any size.

## Development

Python 3.13 managed with [`uv`](https://docs.astral.sh/uv/). `make check` runs everything a change must pass: the lockfile check, `ruff`, `mypy --strict`, `basedpyright`, `deptry`, `pytest` with branch coverage, the test-file check and `gitleaks`. Agent rules are in `AGENTS.md`.

- `make check` — run all checks.
- `make format` — format with `ruff format`.
- `make test` — run the tests.
- `make sync` — sync `.venv` from `uv.lock`.
- `make hooks` — enable the `gitleaks` pre-commit hook.
