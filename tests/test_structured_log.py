"""Tests for structured logging formatting and field validation."""

import io
import json
import logging

import pytest

from codemap.structured_log import (
    InvalidLogFieldError,
    LogFormat,
    build_logger,
)


def test_json_logger_emits_envelope_and_extra_fields() -> None:
    """JSON format includes envelope fields and validated snake_case extras."""
    buffer = io.StringIO()
    logger = build_logger(
        "codemap.test.json",
        log_format=LogFormat.JSON,
        stream=buffer,
    )

    expected_duration_ms = 420
    logger.info(
        "track processed",
        extra={"track_id": "abc-123", "duration_ms": expected_duration_ms},
    )

    payload = json.loads(buffer.getvalue())
    assert payload["level"] == "INFO"
    assert payload["msg"] == "track processed"
    assert payload["source"].startswith("codemap.test.json:")
    assert payload["time"].endswith("Z")
    assert payload["track_id"] == "abc-123"
    assert payload["duration_ms"] == expected_duration_ms


def test_text_logger_emits_sorted_key_value_pairs() -> None:
    """Text format renders a readable line with sorted extra attributes."""
    buffer = io.StringIO()
    logger = build_logger(
        "codemap.test.text",
        log_format=LogFormat.TEXT,
        stream=buffer,
    )

    logger.warning("model fallback", extra={"voice_name": "demo", "attempt": 2})

    output = buffer.getvalue().strip()
    assert "WARNING model fallback" in output
    assert "attempt=2 voice_name='demo'" in output


def _raise_runtime_error() -> None:
    """Trigger a runtime error for exception-logging tests."""
    raise RuntimeError


def test_json_logger_includes_exception_traceback() -> None:
    """Exceptions logged with exc_info are captured in the exception field."""
    buffer = io.StringIO()
    logger = build_logger(
        "codemap.test.exc_json",
        log_format=LogFormat.JSON,
        stream=buffer,
    )

    try:
        _raise_runtime_error()
    except RuntimeError:
        logger.exception("synthesis failed")

    payload = json.loads(buffer.getvalue())
    assert payload["level"] == "ERROR"
    assert payload["msg"] == "synthesis failed"
    assert "RuntimeError" in payload["exception"]


def test_text_logger_includes_exception_traceback() -> None:
    """Exceptions logged in text format append the formatted traceback."""
    buffer = io.StringIO()
    logger = build_logger(
        "codemap.test.exc_text",
        log_format=LogFormat.TEXT,
        stream=buffer,
    )

    try:
        _raise_runtime_error()
    except RuntimeError:
        logger.exception("synthesis failed")

    output = buffer.getvalue()
    assert "ERROR synthesis failed" in output
    assert "RuntimeError" in output


def test_logger_does_not_propagate_to_root() -> None:
    """Built loggers stay isolated from the root logger."""
    buffer = io.StringIO()
    logger = build_logger("codemap.test.isolated", stream=buffer)

    assert logger.propagate is False


def test_non_snake_case_extra_field_raises() -> None:
    """CamelCase extra keys violate structured logging rules and fail fast."""
    buffer = io.StringIO()
    logger = build_logger(
        "codemap.test.camel",
        log_format=LogFormat.JSON,
        stream=buffer,
    )

    with pytest.raises(InvalidLogFieldError, match="snake_case"):
        logger.info("bad attribute", extra={"trackId": "abc-123"})


def test_reserved_extra_field_raises() -> None:
    """Overwriting reserved envelope keys fails fast."""
    buffer = io.StringIO()
    logger = build_logger(
        "codemap.test.reserved",
        log_format=LogFormat.JSON,
        stream=buffer,
    )

    with pytest.raises(InvalidLogFieldError, match="reserved"):
        logger.info("reserved attribute", extra={"source": "override"})


def test_level_filtering_suppresses_lower_severity() -> None:
    """Records below the configured log level are not emitted."""
    buffer = io.StringIO()
    logger = build_logger(
        "codemap.test.level",
        level=logging.WARNING,
        stream=buffer,
    )

    logger.info("ignored debug detail")

    assert buffer.getvalue() == ""
