"""Tests for splitting content into top-level statements."""

import pytest
import tree_sitter_language_pack

from codemap.statement_split import Statement, StatementSplitError, split_statements

PYTHON = """\
import os
import sys

LIMIT = 3; OTHER = 4


@cache
@trace(level=2)
def load(path):
    return path


class Store:
    pass
"""

C = """\
#include <stdio.h>

int counter = 0; // shared

// Adds one.
// Returns the new value.
int bump(void) {
    return ++counter;
}

/* standalone note */

struct point {
    int x;
};
"""


def test_python_statements_start_at_first_decorator_and_merge_shared_lines() -> None:
    """Decorators belong to their def; two statements on one line are one statement."""
    assert split_statements("pkg/mod.py", PYTHON) == (
        Statement(1, 1, None),
        Statement(2, 2, None),
        Statement(4, 4, None),
        Statement(7, 10, "load"),
        Statement(13, 14, "Store"),
    )


def test_python_that_does_not_parse_is_not_split() -> None:
    """Content that is not valid Python falls back to one block."""
    assert split_statements("bad.py", "def broken(:\n") is None


def test_c_comments_join_the_definition_below_and_the_line_they_end() -> None:
    """A comment directly above joins it; a trailing comment joins its line's statement."""
    assert split_statements("src/counter.c", C) == (
        Statement(1, 1, None),
        Statement(3, 3, "counter"),
        Statement(5, 9, "bump"),
        Statement(11, 11, None),
        Statement(13, 15, "point"),
    )


def test_c_that_does_not_parse_is_not_split() -> None:
    """A tree with errors falls back to one block."""
    assert split_statements("bad.c", "int f( {\n") is None


@pytest.mark.parametrize(
    "path", ["README.md", "data.json", "conf.yaml", "notes.txt", "Makefile", "x.unknown"]
)
def test_text_formats_and_unknown_files_are_not_split(path: str) -> None:
    """Markdown, JSON, YAML, plain text and unknown files are shown as one block."""
    assert split_statements(path, "a\nb\n") is None


class _OfflinePack:
    @staticmethod
    def new() -> "_OfflinePack":
        return _OfflinePack()

    def language_with_deadline(self, name: str, deadline_secs: float) -> object:
        message = f"offline: {name} {deadline_secs}"
        raise tree_sitter_language_pack.DownloadError(message)


def test_grammar_download_failure_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no grammar available, the user is told which language failed."""
    monkeypatch.setattr(tree_sitter_language_pack, "Pack", _OfflinePack)

    with pytest.raises(StatementSplitError, match="cannot load the tree-sitter grammar for rust"):
        split_statements("lib.rs", "fn main() {}\n")
