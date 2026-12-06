"""Parse and validate the model's plain-text grouping reply.

The reply format, and the only thing accepted from the model::

    # Setup
    1-13 Imports
    14 Constants

``# NAME`` starts a section; ``A-B NAME`` or ``A NAME`` is a block of statement numbers.
"""

from dataclasses import dataclass
import re

MAX_SECTIONS = 7
MAX_NAME_WORDS = 6

_SECTION_LINE = re.compile(r"#(?:\s+(.*))?")
_BLOCK_LINE = re.compile(r"(\d+)(?:-(\d+))?(?:\s+(.*))?")
_FENCE_OPEN = re.compile(r"(```+|~~~+)\S*")
_FENCE_CLOSE = re.compile(r"```+|~~~+")


@dataclass(frozen=True)
class GroupedBlock:
    """A block holding statements ``first`` through ``last`` (1-based, inclusive)."""

    name: str
    first: int
    last: int


@dataclass(frozen=True)
class GroupedSection:
    """A named section holding one or more blocks in statement order."""

    name: str
    blocks: tuple[GroupedBlock, ...]


class GroupingFormatError(ValueError):
    """The reply does not follow the grouping format; ``errors`` lists every problem found."""

    def __init__(self, errors: list[str]) -> None:
        """Keep every error so the caller can send them all back to the model."""
        super().__init__("\n".join(errors))
        self.errors = tuple(errors)


@dataclass
class _ParsedBlock:
    line: int
    block: GroupedBlock


@dataclass
class _ParsedSection:
    line: int
    name: str
    blocks: list[_ParsedBlock]


def parse_grouping(reply: str, statement_count: int) -> tuple[GroupedSection, ...]:
    """Parse a grouping reply covering statements ``1..statement_count``.

    Raises:
        GroupingFormatError: listing every problem, each naming the reply line it comes from.
    """
    errors: list[str] = []
    sections = _parse_lines(_numbered_lines(reply), errors)
    _check_sections(sections, errors)
    _check_coverage([b for s in sections for b in s.blocks], statement_count, errors)
    if errors:
        raise GroupingFormatError(errors)
    return tuple(GroupedSection(s.name, tuple(b.block for b in s.blocks)) for s in sections)


def _numbered_lines(reply: str) -> list[tuple[int, str]]:
    """Return non-blank stripped lines with their 1-based reply line, minus a wrapping fence."""
    lines = [(n, text.strip()) for n, text in enumerate(reply.splitlines(), start=1)]
    lines = [(n, text) for n, text in lines if text]
    if (
        len(lines) > 1
        and _FENCE_OPEN.fullmatch(lines[0][1])
        and _FENCE_CLOSE.fullmatch(lines[-1][1])
    ):
        return lines[1:-1]
    return lines


def _parse_lines(lines: list[tuple[int, str]], errors: list[str]) -> list[_ParsedSection]:
    """Turn reply lines into sections and blocks, recording malformed lines in ``errors``."""
    sections: list[_ParsedSection] = []
    for n, text in lines:
        if section := _SECTION_LINE.fullmatch(text):
            name = _checked_name(n, section.group(1), errors)
            sections.append(_ParsedSection(n, name, []))
        elif block := _BLOCK_LINE.fullmatch(text):
            first = int(block.group(1))
            last = int(block.group(2) or first)
            name = _checked_name(n, block.group(3), errors)
            if first > last:
                errors.append(f"line {n}: range {first}-{last} goes backwards")
            elif not sections:
                errors.append(f"line {n}: block before any section; start with '# name'")
            else:
                sections[-1].blocks.append(_ParsedBlock(n, GroupedBlock(name, first, last)))
        else:
            errors.append(f"line {n}: expected '# name' or 'a-b name'")
    return sections


def _checked_name(line: int, raw: str | None, errors: list[str]) -> str:
    """Return the stripped name, recording an error if it is empty or too long."""
    name = (raw or "").strip()
    if not name:
        errors.append(f"line {line}: missing name")
    elif len(name.split()) > MAX_NAME_WORDS:
        errors.append(f"line {line}: name has more than {MAX_NAME_WORDS} words")
    return name


def _check_sections(sections: list[_ParsedSection], errors: list[str]) -> None:
    """Record empty sections and a section count outside 1..MAX_SECTIONS."""
    if not sections:
        errors.append("the reply has no sections; start with '# name'")
    if len(sections) > MAX_SECTIONS:
        errors.append(f"{len(sections)} sections; use at most {MAX_SECTIONS}")
    errors.extend(
        f"line {s.line}: section '{s.name}' has no blocks" for s in sections if not s.blocks
    )


def _check_coverage(blocks: list[_ParsedBlock], count: int, errors: list[str]) -> None:
    """Record statements in no block, in two blocks, out of order, or out of range."""
    covered = [0] * (count + 1)
    previous_first = 0
    for parsed in blocks:
        first, last = parsed.block.first, parsed.block.last
        if first < previous_first:
            errors.append(f"line {parsed.line}: blocks must be in statement order")
        previous_first = first
        if first < 1 or last > count:
            errors.append(f"line {parsed.line}: {_statements(first, last)} out of range 1-{count}")
        doubled: list[int] = []
        for statement in range(max(first, 1), min(last, count) + 1):
            if covered[statement]:
                doubled.append(statement)
            covered[statement] += 1
        errors.extend(
            f"line {parsed.line}: {_statements(a, b)} in two blocks" for a, b in _runs(doubled)
        )
    missing = [s for s in range(1, count + 1) if covered[s] == 0]
    errors.extend(f"{_statements(a, b)} in no block" for a, b in _runs(missing))


def _runs(numbers: list[int]) -> list[tuple[int, int]]:
    """Collapse sorted numbers into inclusive runs: [1, 2, 3, 7] -> [(1, 3), (7, 7)]."""
    runs: list[tuple[int, int]] = []
    for n in numbers:
        if runs and runs[-1][1] == n - 1:
            runs[-1] = (runs[-1][0], n)
        else:
            runs.append((n, n))
    return runs


def _statements(first: int, last: int) -> str:
    """Name a statement range in an error: 'statement 4 is' or 'statements 4-6 are'."""
    return f"statement {first} is" if first == last else f"statements {first}-{last} are"
