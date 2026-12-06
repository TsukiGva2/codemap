"""Tests for grouping content into sections, using a fake model client."""

import logging
from pathlib import Path

import pytest

from codemap.grouping import Block, GroupingSettings, Section, group_content
from codemap.openrouter_client import ChatMessage, OpenRouterError

SOURCE = """\
import os
import sys


def load():
    return 1


# helpers below


def save():
    return 2



class Store:
    pass
"""
GOOD_REPLY = "# Setup\n1-2 Imports\n# Storage\n3-4 Load and save\n5 Store\n"
LOGGER = logging.getLogger("test_grouping")


class FakeModel:
    """Answers with canned replies and records every conversation it was sent."""

    def __init__(self, *replies: str) -> None:
        """Keep the replies to give, in order."""
        self.replies = list(replies)
        self.calls: list[list[ChatMessage]] = []

    def complete(self, messages: list[ChatMessage]) -> str:
        """Record the conversation and return the next canned reply."""
        self.calls.append(list(messages))
        return self.replies.pop(0)


def _group(
    model: FakeModel, tmp_path: Path, text: str = SOURCE, **settings: int
) -> tuple[Section, ...]:
    config = GroupingSettings(tmp_path / "cache", max_lines=settings.get("max_lines", 3000))
    return group_content("pkg/store.py", text, model, LOGGER, config)


def test_reply_becomes_line_ranges_covering_every_line(tmp_path: Path) -> None:
    """Every line is in one block, with trailing blank lines trimmed from the shown range.

    Blocks start on their first statement; a comment between defs stays with the block above.
    """
    model = FakeModel(GOOD_REPLY)

    sections = _group(model, tmp_path)

    assert sections == (
        Section("Setup", (Block("Imports", 1, 2),)),
        Section("Storage", (Block("Load and save", 5, 13), Block("Store", 17, 18))),
    )
    user_prompt = model.calls[0][1]["content"]
    assert "4 lines 12-13 def save():" in user_prompt
    assert " 5 def load():" in user_prompt


def test_second_run_uses_the_cache_and_regroup_ignores_it(tmp_path: Path) -> None:
    """The same content calls the model once; --regroup calls it again."""
    model = FakeModel(GOOD_REPLY, GOOD_REPLY)

    first = _group(model, tmp_path)
    second = _group(model, tmp_path)
    regrouped = group_content(
        "pkg/store.py", SOURCE, model, LOGGER, GroupingSettings(tmp_path / "cache", regroup=True)
    )

    assert first == second == regrouped
    assert [len(call) for call in model.calls] == [2, 2]  # first run, then the --regroup run


def test_invalid_reply_is_sent_back_with_its_errors(tmp_path: Path) -> None:
    """Every validation error goes back to the model, which then answers correctly."""
    model = FakeModel("# Setup\n1-2 Imports\nnonsense\n", GOOD_REPLY)

    sections = _group(model, tmp_path)

    assert sections[0].name == "Setup"
    retry = model.calls[1][-1]["content"]
    assert "line 3: expected '# name' or 'a-b name'" in retry
    assert "statements 3-5 are in no block" in retry


def test_repeated_failures_fall_back_to_one_block_per_statement(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """After 3 retries, blocks are named after defs and classes, or by their lines."""
    model = FakeModel(*["bad"] * 4)

    sections = _group(model, tmp_path)

    assert sections == (
        Section(
            "store.py",
            (
                Block("Lines 1\N{EN DASH}1", 1, 1),
                Block("Lines 2\N{EN DASH}2", 2, 2),
                Block("load", 5, 9),
                Block("save", 12, 13),
                Block("Store", 17, 18),
            ),
        ),
    )
    assert [r.message for r in caplog.records] == [
        "model grouping failed; showing one block per statement"
    ]
    assert not (tmp_path / "cache").exists()


def test_unusable_cache_file_is_a_miss(tmp_path: Path) -> None:
    """A cache entry that does not validate is ignored and replaced."""
    _group(FakeModel(GOOD_REPLY), tmp_path)
    cache_file = next((tmp_path / "cache").iterdir())
    cache_file.write_text('{"reply": "garbage"}', encoding="utf-8")
    model = FakeModel(GOOD_REPLY)

    _group(model, tmp_path)

    assert len(model.calls) == 1


@pytest.mark.parametrize(
    ("text", "max_lines", "expected"),
    [
        ("def only():\n    pass\n", 3000, (Section("only", (Block("only", 1, 2),)),)),
        (SOURCE, 10, (Section("store.py", (Block("store.py", 1, 18),)),)),
        ("def broken(:\n", 3000, (Section("store.py", (Block("store.py", 1, 1),)),)),
    ],
    ids=["single statement", "over --max-lines", "does not parse"],
)
def test_no_model_call_needed(
    tmp_path: Path, text: str, max_lines: int, expected: tuple[Section, ...]
) -> None:
    """One statement, too many lines, or unparsable content never call the model."""
    model = FakeModel()

    assert _group(model, tmp_path, text, max_lines=max_lines) == expected
    assert model.calls == []


def test_unwritable_cache_keeps_the_model_result(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A cache that cannot be written is a warning; the valid grouping is still returned."""
    blocked = tmp_path / "cache"
    blocked.write_text("a file where the cache folder should be", encoding="utf-8")

    sections = _group(FakeModel(GOOD_REPLY), tmp_path)

    assert [section.name for section in sections] == ["Setup", "Storage"]
    assert [r.message for r in caplog.records] == ["could not write the grouping cache"]


class UnreachableModel:
    """A model client whose every call fails the way OpenRouterClient does."""

    def complete(self, messages: list[ChatMessage]) -> str:
        """Fail like a client that ran out of retries."""
        message = f"OpenRouter failed after 5 attempts ({len(messages)} messages)"
        raise OpenRouterError(message)


def test_unreachable_model_error_reaches_the_caller(tmp_path: Path) -> None:
    """The model's error is not swallowed into a fallback grouping."""
    config = GroupingSettings(tmp_path / "cache")

    with pytest.raises(OpenRouterError, match="failed after 5 attempts"):
        group_content("pkg/store.py", SOURCE, UnreachableModel(), LOGGER, config)
