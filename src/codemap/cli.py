"""The ``codemap`` command: write one Markdown review of one source file.

File view: ``codemap file.c -o review.md``.
Patch view: ``git diff -R feature -- file.c | codemap --patch file.c - -o review.md``.
"""

import argparse
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import sys

from codemap.grouping import DEFAULT_MAX_LINES, GroupingSettings, Section, group_content
from codemap.markdown_writer import (
    GITHUB_COMMENT_LIMIT,
    ReviewBlock,
    ReviewDocument,
    ReviewSection,
    change_status,
    write_markdown,
)
from codemap.openrouter_client import DEFAULT_MODEL, ModelClient, OpenRouterClient, OpenRouterError
from codemap.patch_apply import (
    DiffLine,
    LineStatus,
    PatchApplyError,
    apply_file_diff,
    place_in_blocks,
)
from codemap.statement_split import StatementSplitError
from codemap.structured_log import build_logger
from codemap.unified_diff import UnifiedDiffError, select_file_diff

CACHE_DIR = Path.home() / ".cache" / "codemap" / "specs"
_USER_ERRORS = (
    OSError,
    UnicodeDecodeError,
    UnifiedDiffError,
    PatchApplyError,
    OpenRouterError,
    StatementSplitError,
)


@dataclass(frozen=True)
class _Content:
    """What gets grouped and shown: heading path, text to group, merged lines, status line."""

    path: str
    text: str
    lines: tuple[DiffLine, ...]
    status: str | None


def main(
    argv: list[str] | None = None,
    client: ModelClient | None = None,
    cache_dir: Path = CACHE_DIR,
) -> int:
    """Run codemap and return the exit code; ``client`` and ``cache_dir`` are for tests."""
    parser = _parser()
    args = parser.parse_args(argv)
    if (args.file is None) == (args.patch is None):
        parser.error("give either FILE or --patch FILE DIFF")
    logger = build_logger("codemap")
    model = client or OpenRouterClient(os.environ.get("OPENROUTER_API_KEY"), args.model)
    settings = GroupingSettings(cache_dir, args.max_lines, args.regroup)
    try:
        content = _patch_content(args.patch, logger) if args.patch else _file_content(args.file)
        sections = group_content(content.path, content.text, model, logger, settings)
    except _USER_ERRORS as err:
        return _fail(logger, err)
    document = ReviewDocument(
        content.path, _review(sections, content.lines), args.title, content.status
    )
    markdown = write_markdown(document)
    output = args.output or f"{args.patch[0] if args.patch else args.file}.codemap.md"
    if output == "-":
        sys.stdout.write(markdown)
    else:
        try:
            Path(output).write_text(markdown, encoding="utf-8")
        except OSError as err:
            return _fail(logger, err)
    if len(markdown) > GITHUB_COMMENT_LIMIT:
        logger.warning(
            "output is too long for a GitHub comment; committed files and gists are fine",
            extra={"characters": len(markdown), "limit": GITHUB_COMMENT_LIMIT},
        )
    return 0


def _fail(logger: logging.Logger, err: Exception) -> int:
    """Report an error users can act on, without a traceback, and return exit code 1."""
    logger.error("codemap failed", extra={"error": str(err)})
    return 1


def _parser() -> argparse.ArgumentParser:
    """Command-line options."""
    parser = argparse.ArgumentParser(
        prog="codemap", description="Write one Markdown file for reviewing one source file."
    )
    parser.add_argument("file", nargs="?", help="file to show (file view)")
    parser.add_argument(
        "--patch",
        nargs=2,
        metavar=("FILE", "DIFF"),
        help="FILE is the base version on disk; DIFF is a unified diff path, or - for stdin",
    )
    parser.add_argument("-o", "--output", help="output path, or - for stdout")
    parser.add_argument("--title", help="italic line at the top, e.g. the branch name")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="OpenRouter model id")
    parser.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    parser.add_argument("--regroup", action="store_true", help="ignore the grouping cache")
    return parser


def _file_content(path: str) -> _Content:
    """The file view: every line unchanged."""
    text = Path(path).read_text(encoding="utf-8")
    lines = tuple(
        DiffLine(LineStatus.UNCHANGED, line, n, n) for n, line in enumerate(_lines(text), 1)
    )
    return _Content(path, text, lines, None)


def _patch_content(patch: list[str], logger: logging.Logger) -> _Content:
    """The patch view: apply the diff to the file on disk and show the new side."""
    file_path, diff_path = patch
    diff_text = (
        sys.stdin.read() if diff_path == "-" else Path(diff_path).read_text(encoding="utf-8")
    )
    file_diff = select_file_diff(diff_text, file_path)
    try:
        old_text: str | None = Path(file_path).read_text(encoding="utf-8")
    except FileNotFoundError:
        old_text = None
    applied = apply_file_diff(file_diff, old_text)
    if applied.offset_hunks:
        logger.info("hunks applied at an offset", extra={"offset_hunks": applied.offset_hunks})
    path = file_diff.new_path if file_diff.is_rename and file_diff.new_path else file_path
    # A deleted file has no new side, so its old content is grouped and shown, all removed.
    grouped_text = (old_text or "") if file_diff.new_path is None else applied.new_text
    return _Content(path, grouped_text, applied.lines, change_status(file_diff, applied))


def _review(
    sections: tuple[Section, ...], lines: tuple[DiffLine, ...]
) -> tuple[ReviewSection, ...]:
    """Fill every grouped block with its lines, removed lines placed where they were."""
    blocks = [block for section in sections for block in section.blocks]
    filled = iter(place_in_blocks(lines, [block.start for block in blocks]))
    return tuple(
        ReviewSection(
            section.name,
            tuple(ReviewBlock(b.name, b.start, b.end, tuple(next(filled))) for b in section.blocks),
        )
        for section in sections
    )


def _lines(text: str) -> list[str]:
    r"""Split on ``\n`` only, keeping endings, as the patch view does."""
    pieces = text.split("\n")
    return [piece + "\n" for piece in pieces[:-1]] + ([pieces[-1]] if pieces[-1] else [])
