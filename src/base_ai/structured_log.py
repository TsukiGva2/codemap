"""Structured logging utilities using injected stdlib loggers.

Production logs emit single-line JSON; local development logs emit compact
human-readable ``key=value`` lines. Extra fields are validated to enforce
``snake_case`` names and prevent overwriting reserved envelope keys.
"""

from datetime import UTC, datetime
from enum import StrEnum
import json
import logging
import re
import sys
from typing import TextIO, override

RESERVED_LOG_KEYS: frozenset[str] = frozenset({"time", "level", "msg", "source"})
_SNAKE_CASE_PATTERN: re.Pattern[str] = re.compile(r"^[a-z][a-z0-9_]*$")
_STANDARD_RECORD_KEYS: frozenset[str] = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys(),
) | frozenset({"asctime", "message"})


class LogFormat(StrEnum):
    """Supported output formats for structured loggers."""

    JSON = "json"
    TEXT = "text"


class InvalidLogFieldError(ValueError):
    """Raised when a structured log field uses a reserved or non-snake_case key."""

    @classmethod
    def reserved_key(cls, key: str) -> "InvalidLogFieldError":
        """Build an error for a reserved envelope key."""
        return cls(f"log attribute {key!r} is reserved")

    @classmethod
    def non_snake_case(cls, key: str) -> "InvalidLogFieldError":
        """Build an error for a key that does not follow snake_case."""
        return cls(f"log attribute {key!r} must be snake_case")


def _extract_extra_fields(record: logging.LogRecord) -> dict[str, object]:
    """Extract and validate user-supplied ``extra`` fields from a log record."""
    extra: dict[str, object] = {}
    for key, value in record.__dict__.items():
        if key in _STANDARD_RECORD_KEYS:
            continue
        if key in RESERVED_LOG_KEYS:
            raise InvalidLogFieldError.reserved_key(key)
        if not _SNAKE_CASE_PATTERN.match(key):
            raise InvalidLogFieldError.non_snake_case(key)
        extra[key] = value
    return extra


def _format_timestamp(created: float) -> str:
    """Format a POSIX timestamp as an ISO-8601 UTC string."""
    return datetime.fromtimestamp(created, tz=UTC).isoformat().replace("+00:00", "Z")


class JsonLogFormatter(logging.Formatter):
    """Format log records as single-line JSON objects."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        """Render a log record as a JSON string."""
        payload: dict[str, object] = {
            "time": _format_timestamp(record.created),
            "level": record.levelname,
            "msg": record.getMessage(),
            "source": f"{record.name}:{record.lineno}",
        }
        payload.update(_extract_extra_fields(record))
        if record.exc_info is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=True)


class TextLogFormatter(logging.Formatter):
    """Format log records as human-readable structured lines for local runs."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        """Render a log record as a structured text line."""
        timestamp = _format_timestamp(record.created)
        parts = [timestamp, record.levelname, record.getMessage()]
        extra = _extract_extra_fields(record)
        parts.extend(f"{key}={value!r}" for key, value in sorted(extra.items()))
        line = " ".join(parts)
        if record.exc_info is not None:
            return f"{line}\n{self.formatException(record.exc_info)}"
        return line


class _ExtraFieldValidator(logging.Filter):
    """Validate structured ``extra`` keys before a record reaches any handler."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        """Raise ``InvalidLogFieldError`` if any ``extra`` key is invalid."""
        _extract_extra_fields(record)
        return True


def build_logger(
    name: str,
    *,
    log_format: LogFormat = LogFormat.TEXT,
    level: int = logging.INFO,
    stream: TextIO | None = None,
) -> logging.Logger:
    """Create an isolated, non-propagating structured logger.

    Args:
        name: Unique logger name, typically the calling module's ``__name__``.
        log_format: Output format (``LogFormat.JSON`` in production,
            ``LogFormat.TEXT`` locally).
        level: Minimum log level emitted by the logger.
        stream: Destination text stream. Defaults to ``sys.stderr``.

    Returns:
        Configured ``logging.Logger`` instance isolated from the root logger.
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False
    logger.handlers.clear()
    logger.filters.clear()
    logger.addFilter(_ExtraFieldValidator())

    handler: logging.StreamHandler[TextIO] = logging.StreamHandler(
        stream if stream is not None else sys.stderr,
    )
    formatter: logging.Formatter
    match log_format:
        case LogFormat.JSON:
            formatter = JsonLogFormatter()
        case LogFormat.TEXT:
            formatter = TextLogFormatter()
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return logger
