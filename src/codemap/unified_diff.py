"""Pick one file's section from unified diff text (``git diff`` or plain ``diff -u``).

Parsing is done by ``unidiff``; this module decodes git's quoted paths, strips ``a/``/``b/``
prefixes, picks the section for the requested file, and refuses sections with no text changes.
Only diff text is read: no git binary, no repository access.
"""

from dataclasses import dataclass
from pathlib import PurePath
import re

from unidiff.errors import UnidiffParseError
from unidiff.patch import PatchedFile, PatchSet

_C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
_OCTAL_DIGITS = 3
_OCTAL_BYTE = re.compile(r"[0-3][0-7]{2}")  # \000-\377; anything else stays literal
_DEV_NULL = "/dev/null"


class UnifiedDiffError(ValueError):
    """The diff text is malformed, or holds no usable section for the requested file."""


@dataclass(frozen=True)
class FileDiff:
    """The chosen file's section. A path is ``None`` on the /dev/null side."""

    old_path: str | None
    new_path: str | None
    is_rename: bool
    patched_file: PatchedFile

    @property
    def display_path(self) -> str:
        """Name the section in messages: its path, or ``old -> new`` for a rename."""
        if self.is_rename:
            return f"{self.old_path} -> {self.new_path}"
        return self.old_path or self.new_path or "?"


def select_file_diff(diff_text: str, file_path: str) -> FileDiff:
    """Parse ``diff_text`` and return the section for ``file_path``.

    A diff holding one file uses that file. Otherwise the section whose old path (new path
    for a new file) matches ``file_path``, comparing path components from the end, is used.

    Raises:
        UnifiedDiffError: the diff does not parse, no section or several match, or the
            match is binary or mode-only.
    """
    try:
        sections = [_file_diff(patched) for patched in PatchSet(diff_text)]
    except UnidiffParseError as err:
        msg = f"cannot parse the diff: {err}"
        raise UnifiedDiffError(msg) from err
    wanted = _path_parts(file_path)
    matches = (
        sections
        if len(sections) == 1
        else [s for s in sections if _same_file(_path_parts(s.old_path or s.new_path), wanted)]
    )
    if len(matches) != 1:
        found = "\n".join(f"  {s.display_path}" for s in sections) or "  (none)"
        problem = "no section matches" if not matches else "several sections match"
        msg = f"{problem} {file_path}; paths in the diff:\n{found}"
        raise UnifiedDiffError(msg)
    chosen = matches[0]
    if chosen.patched_file.is_binary_file:
        msg = f"{chosen.display_path} is a binary change; codemap needs a text diff"
        raise UnifiedDiffError(msg)
    if not len(chosen.patched_file) and chosen.old_path == chosen.new_path:
        msg = f"{chosen.display_path} has no content changes (mode-only section)"
        raise UnifiedDiffError(msg)
    return chosen


def _file_diff(patched: PatchedFile) -> FileDiff:
    """Decode and de-prefix a section's paths and decide whether it is a git rename."""
    old, new = _read_path(patched.source_file), _read_path(patched.target_file)
    if (
        (old or new)
        and (old is None or old.startswith("a/"))
        and (new is None or new.startswith("b/"))
    ):
        old, new = (old and old[2:]), (new and new[2:])
    # Only git's header marks a rename; plain `diff -u old.c new.c` names two files for one.
    is_rename = any(line.startswith("rename from ") for line in patched.patch_info or ())
    if not is_rename and old is not None and new is not None:
        new = old
    return FileDiff(old, new, is_rename, patched)


def _read_path(path: str) -> str | None:
    """Decode a git C-quoted path; /dev/null is None."""
    if path.startswith('"') and path.endswith('"'):
        path = _unquote(path[1:-1])
    return None if path == _DEV_NULL else path


def _unquote(text: str) -> str:
    r"""Decode the inside of a git C-quoted path (``\t``, ``\"``, octal UTF-8 bytes)."""
    out = bytearray()
    pos = 0
    while pos < len(text):
        escape = text[pos + 1 : pos + 1 + _OCTAL_DIGITS] if text[pos] == "\\" else ""
        if escape[:1] in _C_ESCAPES and escape:
            out.append(_C_ESCAPES[escape[0]])
            pos += 2
        elif _OCTAL_BYTE.fullmatch(escape):
            out.append(int(escape, 8))
            pos += 1 + _OCTAL_DIGITS
        else:
            out.extend(text[pos].encode("utf-8", "surrogateescape"))
            pos += 1
    return out.decode("utf-8", "surrogateescape")


def _path_parts(path: str | None) -> list[str]:
    """Split a path into components, ignoring the root, ``.`` and repeated separators."""
    parts = PurePath(path or "")
    return list(parts.parts[1:] if parts.anchor else parts.parts)


def _same_file(diff_parts: list[str], wanted: list[str]) -> bool:
    """Whether the shorter path is a component-wise suffix of the longer one."""
    shorter = min(len(diff_parts), len(wanted))
    return shorter > 0 and diff_parts[-shorter:] == wanted[-shorter:]
