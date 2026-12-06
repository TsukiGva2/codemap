"""Group one file's content into named sections of blocks, asking a model when it helps.

The model only names and groups numbered statements; codemap turns its validated reply into
line ranges. Validated replies are cached by content hash, so a file is grouped only once.
"""

from dataclasses import dataclass
import hashlib
import json
import logging
from pathlib import Path, PurePath

from codemap.grouping_format import (
    GroupedBlock,
    GroupedSection,
    GroupingFormatError,
    parse_grouping,
)
from codemap.openrouter_client import ChatMessage, ModelClient
from codemap.statement_split import Statement, split_statements

DEFAULT_MAX_LINES = 3000
MAX_RETRIES = 3

_FORMAT_HELP = """\
Group the file's numbered top-level statements into 1 to 7 sections of blocks.
Reply with nothing but lines in this format: no prose, no code fences, no JSON.

# Setup
1-13 Imports
14-15 Constants
# Types
16-21 Errors
22 run_voice_conversion

"# NAME" starts a section. "A-B NAME" is a block holding statements A through B;
"A NAME" is a block holding statement A alone. One item per line.
Every section has at least one block. Blocks cover statements 1 to {count} exactly, in order,
with no gaps and no overlaps. Names are plain words, 2 to 4 of them; a block holding a single
function may use the function's name. Group related statements so a reader can review the file
one block at a time."""


@dataclass(frozen=True)
class Block:
    """A named block shown on lines ``start``..``end`` (1-based, inclusive)."""

    name: str
    start: int
    end: int


@dataclass(frozen=True)
class Section:
    """A named section of blocks in file order."""

    name: str
    blocks: tuple[Block, ...]


@dataclass(frozen=True)
class GroupingSettings:
    """Where replies are cached, the size limit for model calls, and whether to skip the cache."""

    cache_dir: Path
    max_lines: int = DEFAULT_MAX_LINES
    regroup: bool = False


def group_content(
    path: str,
    text: str,
    client: ModelClient,
    logger: logging.Logger,
    settings: GroupingSettings,
) -> tuple[Section, ...]:
    """Return the sections for ``text``; every line is in exactly one block.

    Raises:
        OpenRouterError: the model could not be reached.
        StatementSplitError: the language's grammar could not be loaded.
    """
    lines = text.split("\n")
    line_count = len(lines) - (lines[-1] == "")
    file_name = PurePath(path).name
    whole_file = (Section(file_name, (Block(file_name, 1, line_count),)),)
    if line_count > settings.max_lines:
        return whole_file
    statements = split_statements(path, text)
    if not statements:
        return whole_file
    if len(statements) == 1:
        name = _statement_name(statements[0])
        return (Section(name, (Block(name, 1, line_count),)),)
    digest = hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()
    cache_file = settings.cache_dir / f"{digest}.json"
    grouped = None if settings.regroup else _read_cache(cache_file, len(statements))
    if grouped is None and (asked := _ask_model(path, lines, statements, client)):
        grouped, reply = asked
        _write_cache(cache_file, reply, logger)
    if grouped is None:
        logger.warning(
            "model grouping failed; showing one block per statement",
            extra={"path": path, "attempts": MAX_RETRIES + 1},
        )
        blocks = [GroupedBlock(_statement_name(s), n, n) for n, s in enumerate(statements, 1)]
        return (Section(file_name, _line_blocks(blocks, statements, lines, line_count)),)
    flat = [block for section in grouped for block in section.blocks]
    ranged = iter(_line_blocks(flat, statements, lines, line_count))
    return tuple(Section(s.name, tuple(next(ranged) for _ in s.blocks)) for s in grouped)


def _ask_model(
    path: str,
    lines: list[str],
    statements: tuple[Statement, ...],
    client: ModelClient,
) -> tuple[tuple[GroupedSection, ...], str] | None:
    """Ask for a grouping, sending every error back up to MAX_RETRIES times; None on failure.

    Returns the validated grouping and the reply text it came from.
    """
    messages: list[ChatMessage] = [
        {"role": "system", "content": _FORMAT_HELP.format(count=len(statements))},
        {"role": "user", "content": _prompt(path, lines, statements)},
    ]
    for _ in range(MAX_RETRIES + 1):
        reply = client.complete(messages)
        try:
            grouped = parse_grouping(reply, len(statements))
        except GroupingFormatError as err:
            errors = "\n".join(err.errors)
            messages += [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": f"Fix these errors and reply again:\n{errors}"},
            ]
            continue
        return grouped, reply
    return None


def _prompt(path: str, lines: list[str], statements: tuple[Statement, ...]) -> str:
    """The user message: path, numbered content (for reading only) and the statement list."""
    width = len(str(len(lines)))
    numbered = "\n".join(f"{n:>{width}} {line}" for n, line in enumerate(lines, 1))
    listed = "\n".join(
        f"{n} lines {s.start}-{s.end} {lines[s.start - 1].strip()}"
        for n, s in enumerate(statements, 1)
    )
    return f"Path: {path}\n\nContent:\n{numbered}\n\nStatements:\n{listed}"


def _line_blocks(
    blocks: list[GroupedBlock],
    statements: tuple[Statement, ...],
    lines: list[str],
    line_count: int,
) -> tuple[Block, ...]:
    """Each block runs from its first statement to the line before the next block's first.

    The first block starts on line 1 and the last ends on the last line, so lines outside any
    statement stay with the block above them. Trailing blank lines are trimmed from the range.
    """
    starts = [1] + [statements[b.first - 1].start for b in blocks[1:]]
    ends = [start - 1 for start in starts[1:]] + [line_count]
    result: list[Block] = []
    for block, start, end in zip(blocks, starts, ends, strict=True):
        trimmed = end
        while trimmed > start and not lines[trimmed - 1].strip():
            trimmed -= 1
        result.append(Block(block.name, start, trimmed))
    return tuple(result)


def _statement_name(statement: Statement) -> str:
    """A statement's def or class name, or its line range."""
    return statement.name or f"Lines {statement.start}\N{EN DASH}{statement.end}"


def _write_cache(cache_file: Path, reply: str, logger: logging.Logger) -> None:
    """Store a validated reply; failing to store it costs a model call next time, nothing more."""
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps({"reply": reply}), encoding="utf-8")
    except OSError as err:
        logger.warning(
            "could not write the grouping cache",
            extra={"cache_file": str(cache_file), "error": str(err)},
        )


def _read_cache(cache_file: Path, statement_count: int) -> tuple[GroupedSection, ...] | None:
    """Load and re-validate a cached reply; a missing or unusable cache file is a miss."""
    try:
        data: object = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    match data:
        case {"reply": str(reply)}:
            try:
                return parse_grouping(reply, statement_count)
            except GroupingFormatError:
                return None
        case _:
            return None
