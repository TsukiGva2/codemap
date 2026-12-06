"""Write the review document as GitHub-flavored Markdown.

The only HTML is ``<details>`` and ``<summary>``. Changes are colored by GitHub through
```` ```diff ```` fences; a changed block gets a 🟡 at the start of its summary.
"""

from dataclasses import dataclass
import html
import re

from codemap.patch_apply import AppliedPatch, DiffLine, LineStatus
from codemap.unified_diff import FileDiff

GITHUB_COMMENT_LIMIT = 65_536
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]<>#|~&!])")
_BACKTICK_RUN = re.compile(r"`+")
_MIN_FENCE = 3
_MINUS = "\N{MINUS SIGN}"
_DASH = "\N{EN DASH}"


@dataclass(frozen=True)
class ReviewBlock:
    """A named block of lines; in the file view every line is unchanged.

    Its line range is read from the lines themselves, so the label always matches the code.
    """

    name: str
    lines: tuple[DiffLine, ...]


@dataclass(frozen=True)
class ReviewSection:
    """A named section of blocks."""

    name: str
    blocks: tuple[ReviewBlock, ...]


@dataclass(frozen=True)
class ReviewDocument:
    """Everything the writer needs; ``status`` is set in the patch view only."""

    path: str
    sections: tuple[ReviewSection, ...]
    title: str | None = None
    status: str | None = None


def write_markdown(document: ReviewDocument) -> str:
    """Render the document; the result ends with a single newline."""
    parts: list[str] = []
    if document.title:
        parts.append(f"_{escape_markdown(document.title)}_")
    parts.append(f"# {escape_markdown(document.path)}")
    if document.status:
        parts.append(f"_{escape_markdown(document.status)}_")
    for section in document.sections:
        parts.append(f"## {escape_markdown(section.name)}")
        parts.extend(
            _block(block, patch_view=document.status is not None) for block in section.blocks
        )
    return "\n\n".join(parts) + "\n"


def change_status(file_diff: FileDiff, applied: AppliedPatch) -> str:
    """The patch view's status line, e.g. ``modified · 4 hunks · +30 -25`` (with a minus sign)."""
    added = sum(line.status == LineStatus.ADDED for line in applied.lines)
    removed = sum(line.status == LineStatus.REMOVED for line in applied.lines)
    if file_diff.old_path is None:
        kind = "new file"
    elif file_diff.new_path is None:
        kind = "deleted file"
    elif file_diff.is_rename:
        kind = f"renamed from {file_diff.old_path}"
    else:
        hunks = len(file_diff.patched_file)
        kind = f"modified · {hunks} hunk{'s' * (hunks != 1)}"
    return f"{kind} · +{added} {_MINUS}{removed}"


def escape_markdown(text: str) -> str:
    """Backslash-escape characters GitHub would read as Markdown or HTML."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", text)


def _block(block: ReviewBlock, *, patch_view: bool) -> str:
    """One collapsed ``<details>`` block with a fenced body."""
    added = sum(line.status == LineStatus.ADDED for line in block.lines)
    removed = sum(line.status == LineStatus.REMOVED for line in block.lines)
    shown = list(block.lines)
    while shown and shown[-1].status == LineStatus.UNCHANGED and not shown[-1].text.strip():
        shown.pop()  # unchanged trailing blank lines are outside the block's shown range
    lines_label = _range_label(shown)
    if patch_view and (added or removed):
        summary = f"🟡 {block.name} · +{added} {_MINUS}{removed} · {lines_label}"
    else:
        summary = f"{block.name} · {lines_label}"
    body = [
        (line.status.value if patch_view else "") + line.text.removesuffix("\n") for line in shown
    ]
    longest = max((len(run) for line in body for run in _BACKTICK_RUN.findall(line)), default=0)
    fence = "`" * max(_MIN_FENCE, longest + 1)
    code = "\n".join([fence + ("diff" if patch_view else ""), *body, fence])
    # GitHub renders a fence inside <details> only after a blank line following </summary>.
    return (
        f"<details>\n<summary>{html.escape(summary, quote=False)}</summary>\n\n{code}\n\n</details>"
    )


def _range_label(shown: list[DiffLine]) -> str:
    """``lines S-E`` (en dash) in NEW numbers, or OLD numbers when no shown line survives."""
    numbers = [line.new_number for line in shown if line.new_number is not None] or [
        line.old_number for line in shown if line.old_number is not None
    ]
    return f"lines {numbers[0]}{_DASH}{numbers[-1]}" if numbers else "empty"
