"""Apply one file's diff to its old side in memory, the way ``patch`` does, without fuzz.

The file on disk is the diff's old side. Each hunk must match it exactly, either at the
hunk's stated line or at the nearest offset from it. Nothing is ever written to disk.
"""

from bisect import bisect_right
from dataclasses import dataclass
from enum import Enum

from codemap.unified_diff import FileDiff


class PatchApplyError(ValueError):
    """A hunk does not match the file, or the file is missing and the diff does not create it."""


class LineStatus(Enum):
    """Whether a line is in both sides, only the new side, or only the old side."""

    UNCHANGED = " "
    ADDED = "+"
    REMOVED = "-"


@dataclass(frozen=True)
class DiffLine:
    """One line of the merged view; ``text`` keeps its line ending, if it has one.

    ``old_number`` and ``new_number`` are 1-based, and ``None`` on the side the line is not in.
    """

    status: LineStatus
    text: str
    old_number: int | None
    new_number: int | None


@dataclass(frozen=True)
class AppliedPatch:
    """The new file's text and every line in order, removed lines where they were."""

    new_text: str
    lines: tuple[DiffLine, ...]
    offset_hunks: int


def apply_file_diff(file_diff: FileDiff, old_text: str | None) -> AppliedPatch:
    """Apply ``file_diff`` to ``old_text`` (``None`` when the file is not on disk).

    Raises:
        PatchApplyError: the file is missing and the diff does not create it, or a hunk
            cannot be placed.
    """
    if old_text is None and file_diff.old_path is not None:
        msg = f"{file_diff.old_path} is not on disk and the diff does not create it (new file)"
        raise PatchApplyError(msg)
    old_lines = _split_lines(old_text or "")
    builder = _MergedLines(old_lines)
    offset_hunks = 0
    for number, hunk in enumerate(file_diff.patched_file, start=1):
        body = _hunk_body([(line.line_type, line.value) for line in hunk])
        old_side = [text for status, text in body if status != LineStatus.ADDED]
        stated = hunk.source_start - 1 if hunk.source_length else hunk.source_start
        position = _find_hunk(old_lines, old_side, stated, builder.old_index)
        if position is None:
            header = (
                f"@@ -{hunk.source_start},{hunk.source_length} "
                f"+{hunk.target_start},{hunk.target_length} @@"
            )
            msg = (
                f"hunk {number} ({header}) does not match {file_diff.old_path} at or near "
                f"line {hunk.source_start}. The file on disk is likely not the diff's old "
                f"side; make the diff against the file itself: git diff -R <branch> -- FILE"
            )
            raise PatchApplyError(msg)
        offset_hunks += position != stated
        builder.copy_unchanged_until(position)
        for status, text in body:
            builder.add(status, text)
    builder.copy_unchanged_until(len(old_lines))
    lines = tuple(builder.lines)
    new_text = "".join(line.text for line in lines if line.status != LineStatus.REMOVED)
    return AppliedPatch(new_text, lines, offset_hunks)


def place_in_blocks(lines: tuple[DiffLine, ...], block_starts: list[int]) -> list[list[DiffLine]]:
    """Split merged lines into blocks starting at the given 1-based line numbers.

    Line numbers are NEW numbers, or OLD numbers when no line survives (a deleted file). A run
    of removed lines joins the block holding the next surviving line, or the last block at the
    end of the file.

    Raises:
        ValueError: ``block_starts`` is empty, so there is no block to hold the lines.
    """
    if not block_starts:
        msg = "place_in_blocks needs at least one block start"
        raise ValueError(msg)
    deleted = all(line.status == LineStatus.REMOVED for line in lines)
    blocks: list[list[DiffLine]] = [[] for _ in block_starts]
    pending: list[DiffLine] = []
    for line in lines:
        number = line.old_number if deleted else line.new_number
        if number is None:
            pending.append(line)
            continue
        block = blocks[max(bisect_right(block_starts, number) - 1, 0)]
        block.extend(pending)
        block.append(line)
        pending = []
    blocks[-1].extend(pending)
    return blocks


class _MergedLines:
    """Builds the merged line list, numbering each line on the sides it belongs to."""

    def __init__(self, old_lines: list[str]) -> None:
        self.old_lines = old_lines
        self.old_index = 0
        self.new_count = 0
        self.lines: list[DiffLine] = []

    def copy_unchanged_until(self, old_index: int) -> None:
        for text in self.old_lines[self.old_index : old_index]:
            self.add(LineStatus.UNCHANGED, text)

    def add(self, status: LineStatus, text: str) -> None:
        old_number = new_number = None
        if status != LineStatus.ADDED:
            self.old_index += 1
            old_number = self.old_index
        if status != LineStatus.REMOVED:
            self.new_count += 1
            new_number = self.new_count
        self.lines.append(DiffLine(status, text, old_number, new_number))


def _hunk_body(raw: list[tuple[str, str]]) -> list[tuple[LineStatus, str]]:
    r"""Turn unidiff lines into statuses; a ``\ No newline`` marker drops the line's ``\n``."""
    body: list[tuple[LineStatus, str]] = []
    for line_type, value in raw:
        if line_type == "\\":
            if body:
                body[-1] = (body[-1][0], body[-1][1].removesuffix("\n"))
        else:
            body.append((LineStatus(line_type), value))
    return body


def _find_hunk(old_lines: list[str], old_side: list[str], stated: int, start: int) -> int | None:
    """Return where ``old_side`` matches exactly at or after ``start``, nearest to ``stated``."""
    last = len(old_lines) - len(old_side)
    for distance in range(max(stated - start, last - stated, 0) + 1):
        for position in (stated - distance, stated + distance):
            if start <= position <= last and (
                old_lines[position : position + len(old_side)] == old_side
            ):
                return position
    return None


def _split_lines(text: str) -> list[str]:
    r"""Split on ``\n`` only, keeping endings (str.splitlines also splits on \f, \x1c, ...)."""
    pieces = text.split("\n")
    lines = [piece + "\n" for piece in pieces[:-1]]
    return [*lines, pieces[-1]] if pieces[-1] else lines
