"""End-to-end tests of the codemap command, with a fake model and committed fixtures."""

import io
from pathlib import Path
import re
import shutil

import pytest

from codemap.cli import main
from codemap.openrouter_client import ChatMessage

FIXTURES = Path(__file__).parent / "fixtures"
ARGPARSE_USAGE_ERROR = 2
INVENTORY_REPLY = (
    "# Setup\n1-5 Imports and settings\n# Helpers\n6-8 File access\n9-10 Reporting\n"
    "# Main\n11 Entry point\n"
)
C_SOURCE = """\
#include <stdio.h>

int counter = 0;

/* Adds one. */
int bump(void) {
    return ++counter;
}

int main(void) {
    printf("%d\\n", bump());
    return 0;
}
"""


class FakeModel:
    """Answers with canned replies and counts the conversations it was sent."""

    def __init__(self, *replies: str) -> None:
        """Keep the replies to give, in order."""
        self.replies = list(replies)
        self.calls: list[list[ChatMessage]] = []

    def complete(self, messages: list[ChatMessage]) -> str:
        """Record the conversation and return the next canned reply."""
        self.calls.append(messages)
        return self.replies.pop(0)


def _run(tmp_path: Path, model: FakeModel, *argv: str) -> int:
    return main(list(argv), client=model, cache_dir=tmp_path / "cache")


def _code_lines(markdown: str) -> list[str]:
    """Every line inside a code fence, in order."""
    return [
        line
        for body in re.findall(r"\n```\w*\n(.*?)\n```\n", markdown, flags=re.DOTALL)
        for line in body.split("\n")
    ]


def _copy(tmp_path: Path, fixture: str, name: str) -> Path:
    target = tmp_path / name
    shutil.copyfile(FIXTURES / fixture, target)
    return target


def test_file_view_on_python_shows_every_non_blank_line_once(tmp_path: Path) -> None:
    """The default output sits next to the file; each non-blank line is in one block."""
    source = _copy(tmp_path, "apply/inventory_new.txt", "inventory.py")

    assert _run(tmp_path, FakeModel(INVENTORY_REPLY), str(source)) == 0

    markdown = (tmp_path / "inventory.py.codemap.md").read_text(encoding="utf-8")
    expected = [line for line in source.read_text(encoding="utf-8").split("\n") if line.strip()]
    assert [line for line in _code_lines(markdown) if line.strip()] == expected
    assert "<summary>Entry point · lines 37\N{EN DASH}38</summary>" in markdown
    assert "🟡" not in markdown


def test_file_view_on_c_groups_with_tree_sitter(tmp_path: Path) -> None:
    """A second language works the same way, and -o - writes to stdout."""
    source = tmp_path / "counter.c"
    source.write_text(C_SOURCE, encoding="utf-8")
    model = FakeModel("# Setup\n1-2 Includes and state\n# Logic\n3 bump\n4 main\n")
    stdout = io.StringIO()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("sys.stdout", stdout)
        assert _run(tmp_path, model, str(source), "-o", "-") == 0

    markdown = stdout.getvalue()
    assert [line for line in _code_lines(markdown) if line.strip()] == [
        line for line in C_SOURCE.split("\n") if line.strip()
    ]
    assert "<summary>bump · lines 5\N{EN DASH}8</summary>" in markdown
    assert "4 lines 10-13 int main(void) {" in model.calls[0][1]["content"]


def test_patch_view_from_stdin_with_title(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A modified file read with its diff on stdin shows the new file with diff markers."""
    source = _copy(tmp_path, "apply/inventory_old.txt", "inventory.py")
    diff = (FIXTURES / "apply" / "inventory.diff").read_text(encoding="utf-8")
    monkeypatch.setattr("sys.stdin", io.StringIO(diff))
    output = tmp_path / "review.md"

    code = _run(
        tmp_path,
        FakeModel(INVENTORY_REPLY),
        "--patch",
        str(source),
        "-",
        "-o",
        str(output),
        "--title",
        "feature",
    )

    markdown = output.read_text(encoding="utf-8")
    assert code == 0
    assert markdown.startswith(
        f"_feature_\n\n# {_escaped(source)}\n\n_modified · 3 hunks · +7 \N{MINUS SIGN}9_\n"
    )
    assert (
        "<summary>🟡 Entry point · +2 \N{MINUS SIGN}0 · lines 37\N{EN DASH}38</summary>" in markdown
    )
    assert (
        "<summary>🟡 File access · +1 \N{MINUS SIGN}4 · lines 10\N{EN DASH}21</summary>" in markdown
    )
    assert "\n-def cleanup(path):\n" in markdown
    assert source.read_text(encoding="utf-8") == (
        FIXTURES / "apply" / "inventory_old.txt"
    ).read_text(encoding="utf-8")


def test_building_twice_calls_the_model_once(tmp_path: Path) -> None:
    """The second run reads the cache; the output is identical."""
    source = _copy(tmp_path, "apply/inventory_new.txt", "inventory.py")
    model = FakeModel(INVENTORY_REPLY)
    output = tmp_path / "inventory.py.codemap.md"

    _run(tmp_path, model, str(source))
    first = output.read_text(encoding="utf-8")
    _run(tmp_path, model, str(source))

    assert output.read_text(encoding="utf-8") == first
    assert len(model.calls) == 1


@pytest.mark.parametrize(
    ("file_name", "on_disk", "renamed_to", "status"),
    [
        ("added.txt", None, None, "new file · +1 \N{MINUS SIGN}0"),
        ("tail.txt", "last line", None, "deleted file · +0 \N{MINUS SIGN}1"),
        ("notes.txt", "keep\n", "renamed.txt", "renamed from notes.txt · +0 \N{MINUS SIGN}0"),
    ],
)
def test_patch_view_new_deleted_and_renamed_files(
    tmp_path: Path, file_name: str, on_disk: str | None, renamed_to: str | None, status: str
) -> None:
    """Each kind of change gets its heading and status line; a rename uses the new path."""
    source = tmp_path / file_name
    if on_disk is not None:
        source.write_text(on_disk, encoding="utf-8")
    output = tmp_path / "out.md"

    code = _run(
        tmp_path,
        FakeModel(),
        "--patch",
        str(source),
        str(FIXTURES / "diffs" / "kinds.diff"),
        "-o",
        str(output),
    )

    markdown = output.read_text(encoding="utf-8")
    assert code == 0
    heading = renamed_to or _escaped(source)
    assert markdown.startswith(f"# {heading}\n\n_{status}_\n")


def test_hunk_that_does_not_apply_fails_with_a_clear_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit code 1 and the reason on stderr, with no output file."""
    source = tmp_path / "inventory.py"
    source.write_text("something else entirely\n", encoding="utf-8")

    code = _run(
        tmp_path,
        FakeModel(),
        "--patch",
        str(source),
        str(FIXTURES / "apply" / "inventory.diff"),
    )

    assert code == 1
    assert "codemap failed" in capsys.readouterr().err
    assert not (tmp_path / "inventory.py.codemap.md").exists()


def test_offset_hunks_are_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Hunks found away from their stated lines are counted on stderr."""
    old = (FIXTURES / "apply" / "inventory_old.txt").read_text(encoding="utf-8")
    source = tmp_path / "inventory.py"
    source.write_text("# moved\n" + old, encoding="utf-8")

    _run(
        tmp_path,
        FakeModel(INVENTORY_REPLY),
        "--patch",
        str(source),
        str(FIXTURES / "apply" / "inventory.diff"),
    )

    assert "hunks applied at an offset offset_hunks=3" in capsys.readouterr().err


def test_output_too_long_for_a_github_comment_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Over 65,536 characters the output is still written, with a warning."""
    source = tmp_path / "big.txt"
    source.write_text(("y" * 79 + "\n") * 900, encoding="utf-8")

    assert _run(tmp_path, FakeModel(), str(source)) == 0
    assert "too long for a GitHub comment" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [[], ["a.c", "--patch", "a.c", "d.diff"]])
def test_exactly_one_of_file_or_patch(tmp_path: Path, argv: list[str]) -> None:
    """Neither or both is a usage error."""
    with pytest.raises(SystemExit) as caught:
        _run(tmp_path, FakeModel(), *argv)

    assert caught.value.code == ARGPARSE_USAGE_ERROR


def _escaped(path: Path) -> str:
    return str(path).replace("_", "\\_")


def test_empty_file_shows_one_empty_block(tmp_path: Path) -> None:
    """An empty file needs no model call and its block is labelled "empty"."""
    source = tmp_path / "empty.py"
    source.write_text("", encoding="utf-8")

    assert _run(tmp_path, FakeModel(), str(source)) == 0

    markdown = (tmp_path / "empty.py.codemap.md").read_text(encoding="utf-8")
    assert "<summary>empty.py · empty</summary>" in markdown
