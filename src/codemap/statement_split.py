"""Split a file's content into numbered top-level statements for the model to group.

Python uses ``ast``. Other languages use tree-sitter-language-pack, picked by file path; its
grammars are downloaded on first use and cached by the package. Anything else, or content
that does not parse, is not split.
"""

import ast
from dataclasses import dataclass
from typing import cast

from tree_sitter import Language, Node, Parser
import tree_sitter_language_pack

GRAMMAR_DOWNLOAD_TIMEOUT_SECONDS = 60.0
# Text formats shown as one block; ".txt" is in the pack as vimdoc, so it is listed too.
_NOT_SPLIT = frozenset({"markdown", "json", "yaml", "toml", "vimdoc", "csv"})
_PLAIN_TEXT_SUFFIXES = (".txt", ".text")
_DECLARATOR_DEPTH = 4


class StatementSplitError(RuntimeError):
    """The grammar for the file's language could not be downloaded or loaded."""


@dataclass(frozen=True)
class Statement:
    """A top-level statement on lines ``start``..``end`` (1-based, inclusive).

    ``name`` is the def or class name, when the statement defines one.
    """

    start: int
    end: int
    name: str | None


def split_statements(path: str, text: str) -> tuple[Statement, ...] | None:
    """Return the top-level statements of ``text``, or ``None`` when it is not split.

    ``None`` means: not a supported programming language, or the content does not parse.

    Raises:
        StatementSplitError: the language's grammar could not be downloaded or loaded.
    """
    if path.endswith(".py"):
        statements = _python_statements(text)
    elif path.lower().endswith(_PLAIN_TEXT_SUFFIXES):
        statements = None
    else:
        language = tree_sitter_language_pack.detect_language_from_path(path)
        if language is None or language in _NOT_SPLIT:
            return None
        statements = _tree_sitter_statements(language, text)
    return None if statements is None else _merge_shared_lines(statements)


def _python_statements(text: str) -> list[Statement] | None:
    """Split Python with ``ast``; a statement starts at its first decorator."""
    try:
        module = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    statements: list[Statement] = []
    for node in module.body:
        decorators = getattr(node, "decorator_list", cast("list[ast.expr]", []))
        start = min([node.lineno, *(d.lineno for d in decorators)])
        name = getattr(node, "name", None)
        statements.append(Statement(start, node.end_lineno or node.lineno, name))
    return statements


def _tree_sitter_statements(language: str, text: str) -> list[Statement] | None:
    """Split with tree-sitter: the root's named children, a comment joining what it sits on."""
    try:
        grammar = cast(
            "Language",
            tree_sitter_language_pack.Pack.new().language_with_deadline(
                language, GRAMMAR_DOWNLOAD_TIMEOUT_SECONDS
            ),
        )
    except tree_sitter_language_pack.Error as err:
        msg = f"cannot load the tree-sitter grammar for {language}: {err}"
        raise StatementSplitError(msg) from err
    root = Parser(grammar).parse(text.encode("utf-8", "surrogateescape")).root_node
    if root.has_error:
        return None
    statements: list[Statement] = []
    comment: Statement | None = None
    for node in root.named_children:
        start, end = node.start_point.row + 1, _end_row(node) + 1
        if "comment" in node.type:
            if comment and start == comment.end + 1:
                comment = Statement(comment.start, end, None)
                continue
            if comment:
                statements.append(comment)
            comment = Statement(start, end, None)
            continue
        if comment and start == comment.end + 1:
            start = comment.start
        elif comment:
            statements.append(comment)
        comment = None
        statements.append(Statement(start, end, _definition_name(node)))
    if comment:
        statements.append(comment)
    return statements


def _end_row(node: Node) -> int:
    """The last row holding the node's text; a node ending at column 0 ends on the row above."""
    end = node.end_point
    return end.row - 1 if end.column == 0 and end.row > node.start_point.row else end.row


def _definition_name(node: Node) -> str | None:
    """The defined name: a ``name`` field, or the identifier inside C-style declarators."""
    current: Node | None = node
    for _ in range(_DECLARATOR_DEPTH):
        if current is None:
            return None
        named = current.child_by_field_name("name")
        if named is not None and named.text is not None:
            return named.text.decode("utf-8", "replace")
        if current.type.endswith("identifier") and current.text is not None:
            return current.text.decode("utf-8", "replace")
        current = current.child_by_field_name("declarator")
    return None


def _merge_shared_lines(statements: list[Statement]) -> tuple[Statement, ...]:
    """Merge statements that share a line (``a = 1; b = 2``) so line ranges never overlap."""
    merged: list[Statement] = []
    for statement in statements:
        if merged and statement.start <= merged[-1].end:
            previous = merged[-1]
            merged[-1] = Statement(
                previous.start, max(previous.end, statement.end), previous.name or statement.name
            )
        else:
            merged.append(statement)
    return tuple(merged)
