"""Tests for the grouping reply parser and validator."""

import pytest

from codemap.grouping_format import (
    GroupedBlock,
    GroupedSection,
    GroupingFormatError,
    parse_grouping,
)

VALID_REPLY = """\
# Setup
1-13 Imports
14-15 Constants
# Types
16-21 Errors

22-27 Requests and settings
# Voice conversion
28 run_voice_conversion
"""


def _errors(reply: str, count: int) -> tuple[str, ...]:
    with pytest.raises(GroupingFormatError) as caught:
        parse_grouping(reply, count)
    return caught.value.errors


def test_valid_reply_parses_into_sections_and_blocks() -> None:
    """Valid reply parses into sections and blocks."""
    sections = parse_grouping(VALID_REPLY, 28)

    assert sections == (
        GroupedSection(
            "Setup", (GroupedBlock("Imports", 1, 13), GroupedBlock("Constants", 14, 15))
        ),
        GroupedSection(
            "Types",
            (GroupedBlock("Errors", 16, 21), GroupedBlock("Requests and settings", 22, 27)),
        ),
        GroupedSection("Voice conversion", (GroupedBlock("run_voice_conversion", 28, 28),)),
    )


@pytest.mark.parametrize("fence", ["```", "```text", "~~~"])
def test_reply_wrapped_in_code_fence_is_accepted(fence: str) -> None:
    """Reply wrapped in code fence is accepted."""
    closing = fence[:3]
    reply = f"\n{fence}\n{VALID_REPLY}{closing}\n\n"

    assert parse_grouping(reply, 28) == parse_grouping(VALID_REPLY, 28)


def test_gap_names_the_missing_statements() -> None:
    """Gap names the missing statements."""
    reply = "# A\n1-21 First\n25-28 Second\n"

    assert _errors(reply, 28) == ("statements 22-24 are in no block",)


def test_overlap_names_the_line_and_statements() -> None:
    """Overlap names the line and statements."""
    reply = "# A\n1-30 First\n30-31 Second\n"

    assert _errors(reply, 31) == ("line 3: statement 30 is in two blocks",)


def test_blocks_out_of_order_are_rejected() -> None:
    """Blocks out of order are rejected."""
    reply = "# A\n3-4 Later\n1-2 Earlier\n"

    assert _errors(reply, 4) == ("line 3: blocks must be in statement order",)


def test_block_before_any_section_is_rejected() -> None:
    """Block before any section is rejected."""
    reply = "1-2 Orphan\n# A\n3 Rest\n"

    assert _errors(reply, 3) == (
        "line 1: block before any section; start with '# name'",
        "statements 1-2 are in no block",
    )


def test_empty_section_is_rejected() -> None:
    """Empty section is rejected."""
    reply = "# A\n# B\n1-2 Things\n"

    assert _errors(reply, 2) == ("line 1: section 'A' has no blocks",)


@pytest.mark.parametrize(
    ("bad_line", "expected"),
    [
        ("- 3 Things", "line 3: expected '# name' or 'a-b name'"),
        ("3-x Things", "line 3: expected '# name' or 'a-b name'"),
        ("3", "line 3: missing name"),
        ("#", "line 3: missing name"),
        ("3 one two three four five six seven", "line 3: name has more than 6 words"),
    ],
)
def test_malformed_line_is_named_by_reply_line(bad_line: str, expected: str) -> None:
    """Malformed line is named by reply line."""
    reply = f"# A\n1-2 Things\n{bad_line}\n"

    assert expected in _errors(reply, 3)


def test_more_than_seven_sections_is_rejected() -> None:
    """More than seven sections is rejected."""
    reply = "".join(f"# Section {n}\n{n} Block\n" for n in range(1, 9))

    assert _errors(reply, 8) == ("8 sections; use at most 7",)


def test_reversed_and_out_of_range_blocks_are_rejected() -> None:
    """Reversed and out of range blocks are rejected."""
    reply = "# A\n2-1 Backwards\n1-5 Too far\n"

    assert _errors(reply, 3) == (
        "line 2: range 2-1 goes backwards",
        "line 3: statements 1-5 are out of range 1-3",
    )


def test_empty_reply_reports_no_sections_and_missing_statements() -> None:
    """Empty reply reports no sections and missing statements."""
    assert _errors("\n\n", 2) == (
        "the reply has no sections; start with '# name'",
        "statements 1-2 are in no block",
    )


def test_error_message_joins_every_error() -> None:
    """Error message joins every error."""
    error = GroupingFormatError(["line 1: a", "line 2: b"])

    assert str(error) == "line 1: a\nline 2: b"
