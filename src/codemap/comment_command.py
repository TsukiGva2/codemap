"""Read the "/codemap <path>" command from a pull request comment, for the GitHub Action.

The comment is untrusted: the path must stay inside the repository, because codemap reads it
from disk and posts what it reads.
"""

import os
from pathlib import PurePosixPath
import re
import sys

from codemap.structured_log import build_logger

_COMMAND = re.compile(r"/codemap\s+(.*\S)\s*")
_DELETE = 0x7F
_FIRST_PRINTABLE = 0x20


class CommentCommandError(ValueError):
    """The comment asks for a path outside the repository or one that is not a plain name."""


def read_comment_path(body: str) -> str | None:
    """Return the path from a "/codemap <path>" first line, or None for any other comment.

    Raises:
        CommentCommandError: the path is absolute, has a ".." component, starts with "-",
            or holds control characters.
    """
    first_line = body.split("\n", 1)[0].removesuffix("\r")
    match = _COMMAND.fullmatch(first_line)
    if match is None:
        return None
    path = match.group(1)
    problem = None
    if any(ord(char) < _FIRST_PRINTABLE or ord(char) == _DELETE for char in path):
        problem = "it holds control characters"
    elif path.startswith("/"):
        problem = "it is absolute"
    elif ".." in PurePosixPath(path).parts:
        problem = 'it has a ".." component'
    elif path.startswith("-"):
        problem = 'it starts with "-"'
    if problem:
        msg = f"refusing {path!r}: {problem}; use a relative path inside the repository"
        raise CommentCommandError(msg)
    return path


def main() -> int:
    """Print the path from $CODEMAP_COMMENT; print nothing for other comments; 1 if refused."""
    try:
        path = read_comment_path(os.environ.get("CODEMAP_COMMENT", ""))
    except CommentCommandError as err:
        build_logger("codemap.comment").error("comment path refused", extra={"error": str(err)})
        return 1
    if path is not None:
        sys.stdout.write(f"{path}\n")
    return 0
