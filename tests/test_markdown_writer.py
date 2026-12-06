"""Tests for the Markdown writer: snapshots of whole documents plus focused cases."""

from pathlib import Path

from codemap.markdown_writer import (
    ReviewBlock,
    ReviewDocument,
    ReviewSection,
    change_status,
    escape_markdown,
    write_markdown,
)
from codemap.patch_apply import DiffLine, LineStatus, apply_file_diff, place_in_blocks
from codemap.unified_diff import select_file_diff

FIXTURES = Path(__file__).parent / "fixtures"
SNAPSHOTS = FIXTURES / "markdown"
U, A, R = LineStatus.UNCHANGED, LineStatus.ADDED, LineStatus.REMOVED


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def inventory_patch_document() -> ReviewDocument:
    """The inventory fixture's patch view, grouped into four blocks by hand."""
    file_diff = select_file_diff(_read("apply/inventory.diff"), "inventory.py")
    applied = apply_file_diff(file_diff, _read("apply/inventory_old.txt"))
    starts = [1, 10, 24, 37]
    names = ["Imports and settings", "File access", "Reporting", "Entry point"]
    blocks = place_in_blocks(applied.lines, starts)
    review = [ReviewBlock(name, tuple(lines)) for name, lines in zip(names, blocks, strict=True)]
    return ReviewDocument(
        "inventory.py",
        (
            ReviewSection("Setup", tuple(review[:1])),
            ReviewSection("Helpers", tuple(review[1:3])),
            ReviewSection("Main", tuple(review[3:])),
        ),
        title="feature_branch",
        status=change_status(file_diff, applied),
    )


def inventory_file_document() -> ReviewDocument:
    """The new inventory file in the file view, as one block."""
    text = _read("apply/inventory_new.txt")
    lines = tuple(
        DiffLine(U, line, n, n) for n, line in enumerate(text.splitlines(keepends=True), 1)
    )
    block = ReviewBlock("Everything", lines)
    return ReviewDocument("inventory.py", (ReviewSection("Inventory", (block,)),))


def test_patch_view_matches_snapshot() -> None:
    """The whole patch-view document is stable, byte for byte."""
    expected = (SNAPSHOTS / "inventory_patch.md").read_text(encoding="utf-8")

    assert write_markdown(inventory_patch_document()) == expected


def test_file_view_matches_snapshot() -> None:
    """The file view uses a plain fence with no markers and no status line."""
    expected = (SNAPSHOTS / "inventory_file.md").read_text(encoding="utf-8")

    assert write_markdown(inventory_file_document()) == expected


def test_yellow_marker_only_on_changed_blocks() -> None:
    """Changed blocks get 🟡 and counts; unchanged blocks get neither."""
    output = write_markdown(inventory_patch_document())

    assert (
        "<summary>🟡 Imports and settings · +2 \N{MINUS SIGN}1 · lines 1\N{EN DASH}7</summary>"
        in output
    )
    assert (
        "<summary>🟡 File access · +1 \N{MINUS SIGN}4 · lines 10\N{EN DASH}21</summary>" in output
    )
    assert "<summary>🟡 Reporting · +2 \N{MINUS SIGN}4 · lines 24\N{EN DASH}36</summary>" in output
    assert (
        "<summary>🟡 Entry point · +2 \N{MINUS SIGN}0 · lines 37\N{EN DASH}38</summary>" in output
    )
    unchanged = ReviewBlock("Quiet", (DiffLine(U, "x\n", 1, 1),))
    quiet = write_markdown(ReviewDocument("q.c", (ReviewSection("S", (unchanged,)),), status="s"))
    assert "<summary>Quiet · lines 1\N{EN DASH}1</summary>" in quiet


def test_fence_is_longer_than_any_backtick_run_in_the_code() -> None:
    """Code holding ```` ```` ```` cannot close the fence early."""
    lines = (DiffLine(A, "doc = '````'\n", None, 1), DiffLine(R, "x = `y`\n", 1, None))
    block = ReviewBlock("Fences", lines)

    output = write_markdown(ReviewDocument("a.py", (ReviewSection("S", (block,)),), status="s"))

    assert "\n`````diff\n+doc = '````'\n-x = `y`\n`````\n" in output


def test_summary_is_html_escaped_and_headings_are_markdown_escaped() -> None:
    """Names with <, & and _ render literally on GitHub."""
    block = ReviewBlock("a<b> & c_d", (DiffLine(U, "<b>\n", 1, 1),))
    document = ReviewDocument(
        "src/my_file.c", (ReviewSection("*Types* <T>", (block,)),), title="fix_#12"
    )

    output = write_markdown(document)

    assert output.startswith("_fix\\_\\#12_\n\n# src/my\\_file.c\n\n## \\*Types\\* \\<T\\>\n\n")
    assert "<summary>a&lt;b&gt; &amp; c_d · lines 1\N{EN DASH}1</summary>" in output
    assert "\n```\n<b>\n```\n" in output


def test_escape_markdown_leaves_plain_text_alone() -> None:
    """Letters, digits, spaces, dots, slashes and dashes need no escaping."""
    assert escape_markdown("src/file-name.c v2") == "src/file-name.c v2"


def test_status_lines_for_each_kind_of_change() -> None:
    """New, deleted and renamed files have their own status wording."""
    kinds = _read("diffs/kinds.diff")
    cases = {"added.txt": None, "tail.txt": "last line", "notes.txt": "keep\n"}
    statuses: list[str] = []
    for path, old_text in cases.items():
        file_diff = select_file_diff(kinds, path)
        statuses.append(change_status(file_diff, apply_file_diff(file_diff, old_text)))

    assert statuses == [
        "new file · +1 \N{MINUS SIGN}0",
        "deleted file · +0 \N{MINUS SIGN}1",
        "renamed from notes.txt · +0 \N{MINUS SIGN}0",
    ]


def test_single_hunk_is_singular() -> None:
    """One hunk reads "1 hunk", not "1 hunks"."""
    file_diff = select_file_diff(_read("diffs/no_newline.diff"), "tail.txt")

    status = change_status(file_diff, apply_file_diff(file_diff, "last line"))

    assert status == "modified · 1 hunk · +2 \N{MINUS SIGN}1"


def _summary(block: ReviewBlock) -> str:
    output = write_markdown(ReviewDocument("a.py", (ReviewSection("S", (block,)),), status="s"))
    return output.split("<summary>", 1)[1].split("</summary>", 1)[0]


def test_unchanged_trailing_blank_lines_are_trimmed_from_code_and_range() -> None:
    """The label and the code end on the same line."""
    lines = (DiffLine(U, "x = 1\n", 4, 4), DiffLine(U, "\n", 5, 5), DiffLine(U, "  \n", 6, 6))

    output = write_markdown(
        ReviewDocument("a.py", (ReviewSection("S", (ReviewBlock("Tail", lines),)),))
    )

    assert "<summary>Tail · lines 4\N{EN DASH}4</summary>" in output
    assert "\n```\nx = 1\n```\n" in output


def test_added_trailing_blank_lines_stay_and_count_in_the_range() -> None:
    """Blank lines that are part of the change are shown, and the range covers them."""
    lines = (DiffLine(U, "x = 1\n", 4, 4), DiffLine(A, "\n", None, 5))

    assert _summary(ReviewBlock("Grow", lines)).endswith("lines 4\N{EN DASH}5")


def test_block_starting_with_removed_lines_is_labelled_by_its_surviving_lines() -> None:
    """Removed lines have no new number; the range uses the new numbers around them."""
    lines = (DiffLine(R, "old\n", 7, None), DiffLine(U, "kept\n", 8, 6))

    assert _summary(ReviewBlock("Shrink", lines)).endswith("lines 6\N{EN DASH}6")


def test_deleted_file_block_is_labelled_by_old_line_numbers() -> None:
    """With nothing surviving, the range is in old numbers."""
    lines = (DiffLine(R, "a\n", 1, None), DiffLine(R, "b\n", 2, None))

    assert _summary(ReviewBlock("Gone", lines)).endswith("lines 1\N{EN DASH}2")


def test_empty_block_says_empty() -> None:
    """An empty file has no line range to show."""
    output = write_markdown(
        ReviewDocument("e.py", (ReviewSection("S", (ReviewBlock("e.py", ()),)),))
    )

    assert "<summary>e.py · empty</summary>" in output
    assert "\n```\n```\n" in output
