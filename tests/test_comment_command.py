"""Tests for reading the "/codemap <path>" pull request comment."""

import pytest

from codemap.comment_command import CommentCommandError, main, read_comment_path


@pytest.mark.parametrize(
    ("body", "path"),
    [
        ("/codemap src/file.c", "src/file.c"),
        ("/codemap   src/my file.c  \r\nthanks!", "src/my file.c"),
        ("/codemap src/.hidden/ok..c", "src/.hidden/ok..c"),
        ("/codemap\tREADME.md", "README.md"),
    ],
)
def test_command_gives_the_path(body: str, path: str) -> None:
    """Only the first line counts; spaces around the path are ignored."""
    assert read_comment_path(body) == path


@pytest.mark.parametrize(
    "body", ["please /codemap x.c", "/codemap", "/codemap   ", "/codemapx.c", "", "\n/codemap x.c"]
)
def test_other_comments_are_not_commands(body: str) -> None:
    """A comment that does not start with "/codemap <path>" is ignored."""
    assert read_comment_path(body) is None


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("/codemap /etc/passwd", "absolute"),
        ("/codemap ../secrets", ".."),
        ("/codemap a/b/../../etc/passwd", ".."),
        ("/codemap foo/bar/../..", ".."),
        ("/codemap -o x", "-"),
        ("/codemap a\x00b", "control"),
        ("/codemap a\x1bb", "control"),
    ],
)
def test_paths_that_could_leave_the_repository_are_refused(body: str, reason: str) -> None:
    """Absolute paths, ".." components, option-like names and control characters are refused."""
    with pytest.raises(CommentCommandError, match=reason):
        read_comment_path(body)


def test_main_prints_the_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The action reads the path from stdout."""
    monkeypatch.setenv("CODEMAP_COMMENT", "/codemap src/file.c")

    assert main() == 0
    assert capsys.readouterr().out == "src/file.c\n"


def test_main_prints_nothing_for_other_comments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Empty output tells the action there is nothing to do."""
    monkeypatch.delenv("CODEMAP_COMMENT", raising=False)

    assert main() == 0
    assert capsys.readouterr().out == ""


def test_main_refuses_with_exit_code_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refused path prints nothing on stdout and says why on stderr."""
    monkeypatch.setenv("CODEMAP_COMMENT", "/codemap ../x")

    assert main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "comment path refused" in captured.err
