"""Tests for applying a diff in memory and placing removed lines into blocks."""

from pathlib import Path

import pytest

from codemap.patch_apply import (
    DiffLine,
    LineStatus,
    PatchApplyError,
    apply_file_diff,
    place_in_blocks,
)
from codemap.unified_diff import FileDiff, select_file_diff

FIXTURES = Path(__file__).parent / "fixtures"
INVENTORY_OLD = (FIXTURES / "apply" / "inventory_old.txt").read_text(encoding="utf-8")
INVENTORY_NEW = (FIXTURES / "apply" / "inventory_new.txt").read_text(encoding="utf-8")
U, A, R = LineStatus.UNCHANGED, LineStatus.ADDED, LineStatus.REMOVED


def _file_diff(fixture: str, file_path: str) -> FileDiff:
    return select_file_diff((FIXTURES / fixture).read_text(encoding="utf-8"), file_path)


def test_hunks_at_stated_lines_rebuild_the_new_file_exactly() -> None:
    """Three hunks with git's default context rebuild the real new version byte for byte."""
    applied = apply_file_diff(_file_diff("apply/inventory.diff", "inventory.py"), INVENTORY_OLD)

    assert applied.new_text == INVENTORY_NEW
    assert applied.offset_hunks == 0
    assert "".join(line.text for line in applied.lines if line.status != A) == INVENTORY_OLD


def test_hunks_at_an_offset_are_found_and_counted() -> None:
    """Lines added above every hunk shift them; each is found at the nearest exact match."""
    header = "# extra line one\n# extra line two\n"

    file_diff = _file_diff("apply/inventory.diff", "inventory.py")

    applied = apply_file_diff(file_diff, header + INVENTORY_OLD)

    assert applied.new_text == header + INVENTORY_NEW
    assert applied.offset_hunks == len(file_diff.patched_file)


def test_hunk_that_cannot_be_placed_names_it_and_suggests_the_fix() -> None:
    """A context line that no longer matches anywhere is a clear error, not a fuzzy apply."""
    old = INVENTORY_OLD.replace("    return total\n", "    return int(total)\n")

    with pytest.raises(PatchApplyError) as caught:
        apply_file_diff(_file_diff("apply/inventory.diff", "inventory.py"), old)

    message = str(caught.value)
    assert message.startswith("hunk 2 (@@ -17,10 +18,7 @@) does not match inventory.py")
    assert "git diff -R <branch> -- FILE" in message


def test_new_file_applies_to_an_empty_old_side() -> None:
    """A new file is not on disk; its old side is empty."""
    applied = apply_file_diff(_file_diff("diffs/kinds.diff", "added.txt"), None)

    assert applied.new_text == "fresh\n"
    assert applied.lines == (DiffLine(A, "fresh\n", None, 1),)


def test_missing_file_that_the_diff_does_not_create_is_an_error() -> None:
    """Only a new-file diff may apply to a file that is not on disk."""
    with pytest.raises(PatchApplyError, match="not on disk and the diff does not create it"):
        apply_file_diff(_file_diff("apply/inventory.diff", "inventory.py"), None)


def test_deleted_file_removes_every_line() -> None:
    """A deleted file's new side is empty; the old content is kept as removed lines."""
    applied = apply_file_diff(_file_diff("diffs/kinds.diff", "tail.txt"), "last line")

    assert applied.new_text == ""
    assert applied.lines == (DiffLine(R, "last line", 1, None),)


def test_rename_without_hunks_keeps_content() -> None:
    """A pure rename has no hunks; every line is unchanged."""
    applied = apply_file_diff(_file_diff("diffs/kinds.diff", "notes.txt"), "keep\n")

    assert applied.new_text == "keep\n"
    assert applied.lines == (DiffLine(U, "keep\n", 1, 1),)


def test_no_newline_at_end_of_file_is_kept_byte_identical() -> None:
    """The marker strips the line ending from the line before it, on either side."""
    applied = apply_file_diff(_file_diff("diffs/no_newline.diff", "tail.txt"), "last line")

    assert applied.new_text == "last line\nnew last"


def test_form_feed_does_not_split_a_line() -> None:
    r"""Only \n ends a line, as in the diff, so a \f inside a line still matches."""
    diff = "--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n a\fb\n-c\n+d\n"

    applied = apply_file_diff(select_file_diff(diff, "x"), "a\fb\nc\n")

    assert applied.new_text == "a\fb\nd\n"


def _lines(spec: str) -> tuple[DiffLine, ...]:
    """Build merged lines from markers, e.g. " -+ " (text is the marker's index)."""
    old = new = 0
    lines: list[DiffLine] = []
    for index, marker in enumerate(spec):
        status = LineStatus(marker)
        old += status != A
        new += status != R
        lines.append(
            DiffLine(status, str(index), old if status != A else None, new if status != R else None)
        )
    return tuple(lines)


def _texts(blocks: list[list[DiffLine]]) -> list[list[str]]:
    return [[line.text for line in block] for block in blocks]


def test_removal_mid_file_joins_the_block_of_the_next_surviving_line() -> None:
    """Removed lines 2-3 sit before new line 2, which starts the second block."""
    blocks = place_in_blocks(_lines(" -- +"), [1, 2])

    assert _texts(blocks) == [["0"], ["1", "2", "3", "4"]]


def test_removal_at_end_of_file_joins_the_last_block() -> None:
    """With no surviving line after them, removed lines stay in the last block."""
    blocks = place_in_blocks(_lines("  --"), [1, 2])

    assert _texts(blocks) == [["0"], ["1", "2", "3"]]


def test_deleted_file_is_placed_by_old_line_numbers() -> None:
    """When nothing survives, blocks are given as OLD line numbers."""
    blocks = place_in_blocks(_lines("---"), [1, 3])

    assert _texts(blocks) == [["0", "1"], ["2"]]


def test_zero_context_insertion_goes_after_the_stated_old_line() -> None:
    """In `git diff -U0`, `@@ -5,0 +6,2 @@` inserts after old line 5, not before it."""
    file_diff = _file_diff("apply/zero_context.diff", "f.txt")

    applied = apply_file_diff(file_diff, "1\n2\n3\n4\n5\n6\n7\n")

    assert applied.new_text == "1\n2\n3\n4\n5\nA\nB\n6\n7\n"
    assert applied.offset_hunks == 0


def test_placing_lines_needs_at_least_one_block() -> None:
    """With no block to hold them, lines would be lost; that is an error, not an empty result."""
    with pytest.raises(ValueError, match="at least one block start"):
        place_in_blocks(_lines(" "), [])
