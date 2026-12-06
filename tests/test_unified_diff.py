"""Tests for picking one file's section from unified diff text."""

from pathlib import Path
import re

import pytest

from codemap.unified_diff import UnifiedDiffError, select_file_diff

FIXTURES = Path(__file__).parent / "fixtures" / "diffs"


def _diff(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_quoted_path_is_decoded() -> None:
    """Git's C-quoted path with a space and UTF-8 octal escapes decodes to the real name."""
    chosen = select_file_diff(_diff("quoted_path.diff"), "my file é.txt")

    assert (chosen.old_path, chosen.new_path) == ("my file é.txt", "my file é.txt")


def test_no_prefix_diff_keeps_paths_as_written() -> None:
    """A --no-prefix diff has no a/ b/ to strip."""
    chosen = select_file_diff(_diff("no_prefix.diff"), "src/calc.py")

    assert chosen.old_path == "src/calc.py"


def test_plain_diff_u_is_not_a_rename() -> None:
    """Plain `diff -u old new` names two files for one; only git's header marks a rename."""
    chosen = select_file_diff(_diff("plain_diff_u.diff"), "old_calc.py")

    assert (chosen.old_path, chosen.new_path, chosen.is_rename) == (
        "old_calc.py",
        "old_calc.py",
        False,
    )
    assert len(chosen.patched_file) == 1


@pytest.mark.parametrize("file_path", ["src/calc.py", "./src/calc.py", "/home/me/repo/src/calc.py"])
def test_multi_file_diff_picks_section_by_path_suffix(file_path: str) -> None:
    """Path components are compared from the end."""
    chosen = select_file_diff(_diff("multi_file.diff"), file_path)

    assert chosen.old_path == "src/calc.py"


def test_no_matching_section_lists_paths() -> None:
    """The error lists every path found in the diff."""
    with pytest.raises(UnifiedDiffError) as caught:
        select_file_diff(_diff("multi_file.diff"), "other/calc.py")

    assert str(caught.value) == (
        "no section matches other/calc.py; paths in the diff:\n  notes.txt\n  src/calc.py"
    )


def test_several_matching_sections_is_an_error() -> None:
    """Two sections ending in the same name are ambiguous for a bare file name."""
    text = _diff("multi_file.diff") + _diff("no_prefix.diff").replace("src/", "lib/")

    with pytest.raises(UnifiedDiffError, match=re.escape("several sections match calc.py")):
        select_file_diff(text, "calc.py")


def test_empty_diff_has_no_sections() -> None:
    """An empty diff names no paths."""
    with pytest.raises(UnifiedDiffError, match=r"paths in the diff:\n  \(none\)"):
        select_file_diff("", "x.c")


def test_binary_section_is_refused() -> None:
    """A binary section has no lines to show."""
    with pytest.raises(UnifiedDiffError, match=re.escape("logo.bin is a binary change")):
        select_file_diff(_diff("binary.diff"), "logo.bin")


def test_mode_only_section_is_refused() -> None:
    """A section that only changes the file mode has no content changes."""
    with pytest.raises(UnifiedDiffError, match=re.escape("src/calc.py has no content changes")):
        select_file_diff(_diff("kinds.diff"), "src/calc.py")


def test_new_file_is_picked_by_new_path() -> None:
    """A new file has no old path, so its new path is matched."""
    chosen = select_file_diff(_diff("kinds.diff"), "added.txt")

    assert (chosen.old_path, chosen.new_path) == (None, "added.txt")


def test_deleted_file_has_no_new_path() -> None:
    """A deleted file's new side is /dev/null."""
    chosen = select_file_diff(_diff("kinds.diff"), "tail.txt")

    assert (chosen.old_path, chosen.new_path) == ("tail.txt", None)


def test_git_rename_keeps_both_paths() -> None:
    """A git rename is matched by its old path and keeps the new one for the heading."""
    chosen = select_file_diff(_diff("kinds.diff"), "notes.txt")

    assert (chosen.old_path, chosen.new_path, chosen.is_rename) == (
        "notes.txt",
        "renamed.txt",
        True,
    )
    assert chosen.display_path == "notes.txt -> renamed.txt"


def test_no_newline_marker_is_kept_out_of_content() -> None:
    """The marker is its own line type, so applying can tell content from the marker."""
    hunk = select_file_diff(_diff("no_newline.diff"), "tail.txt").patched_file[0]

    assert [line.value for line in hunk.target_lines()] == ["last line\n", "new last\n"]
    assert [line.line_type for line in hunk if line.line_type == "\\"] == ["\\", "\\"]


def test_truncated_hunk_is_a_parse_error() -> None:
    """A hunk shorter than its header says is reported, not silently accepted."""
    with pytest.raises(UnifiedDiffError, match="cannot parse the diff"):
        select_file_diff("--- a/x\n+++ b/x\n@@ -1,3 +1,3 @@\n a\n-b\n", "x")


def test_quoted_path_named_escapes_are_decoded() -> None:
    r"""Git writes a tab and a double quote in a path as \t and \"."""
    text = '--- "a/x\\ty\\"z.c"\n+++ "b/x\\ty\\"z.c"\n@@ -1 +1 @@\n-a\n+b\n'

    assert select_file_diff(text, "x").old_path == 'x\ty"z.c'


@pytest.mark.parametrize("escape", ["888", "777", "3٣3"])
def test_malformed_octal_escape_is_kept_literally(escape: str) -> None:
    r"""Diff text is untrusted: \888, \777 (over one byte) or non-ASCII digits must not crash."""
    text = f'--- "a/x\\{escape}.c"\n+++ "b/x\\{escape}.c"\n@@ -1 +1 @@\n-a\n+b\n'

    assert select_file_diff(text, "x").old_path == f"x\\{escape}.c"
