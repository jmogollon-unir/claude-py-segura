"""Structured (JSON lines) application log.

Everything is sanitized before it becomes a log record, so no handler can receive
control characters, whole e-mail addresses or secrets.
"""

import json
import logging
import re
import sys
import traceback
from collections.abc import Mapping
from datetime import UTC, datetime

from pydantic import ValidationError

LOGGER_NAME = "ticketflow"
_logger = logging.getLogger(LOGGER_NAME)

_MAX_VALUE = 500
_MAX_ERROR = 2000
# Control characters, Unicode line separators and bidirectional overrides.
_CONTROL = re.compile("[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]+")
_EMAIL = re.compile(r"""([^\s@"'<>(),;:\[\]/=?&])[^\s@"'<>(),;:\[\]/=?&]*@([^\s@"'<>(),;:\[\]/?&]+)""")
_SECRETS = (
    (re.compile(r"(?i)\b(bearer|basic)\s+[^\s\"',;]+"), r"\1 [redacted]"),
    (
        re.compile(
            r"(?i)\b(\w*(?:password|passwd|token|secret|authorization|cookie)|code)"
            r"([\"']?\s*[=:]\s*)(?!bearer\b|basic\b)[\"']?[^\s&,;\"'}]+[\"']?"
        ),
        r"\1\2[redacted]",
    ),
    (re.compile(r"\$argon2[^\s\"']+"), "[redacted]"),
    # Anything long and random enough to be a token or a digest.
    (re.compile(r"[A-Za-z0-9_-]{40,}"), "[redacted]"),
    (re.compile(r"input_value=.*?(?=, input_type=|\]|$)"), "input_value=[redacted]"),
)
_SENSITIVE_KEYS = re.compile(r"(?i)password|passwd|token|secret|authorization|cookie|^code$")


def mask_email(address: str) -> str:
    return _EMAIL.sub(r"\1***@\2", address)


def sanitize(value, limit: int = _MAX_VALUE):
    """Makes any value safe to write to a log."""
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, Mapping):
        return {
            sanitize(str(key)): "[redacted]"
            if _SENSITIVE_KEYS.search(str(key))
            else sanitize(item, limit)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [sanitize(item, limit) for item in value]
    text = _CONTROL.sub(" ", str(value))
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return mask_email(text)[:limit]


def describe_exception(error: BaseException) -> dict:
    """Type, message and call frames, without local variables or multi-line text."""
    if isinstance(error, ValidationError):
        # The default message quotes the rejected input.
        message = str([(item["loc"], item["type"]) for item in error.errors()])
    else:
        message = str(error)
    frames = traceback.extract_tb(error.__traceback__)
    return {
        "type": type(error).__name__,
        "message": sanitize(message, _MAX_ERROR),
        "frames": [f"{f.filename}:{f.lineno} {f.name}" for f in frames[-15:]],
    }


def _entry(level: int, event: str, fields: dict) -> str:
    payload = {
        "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "level": logging.getLevelName(level),
        "event": event,
        **fields,
    }
    return json.dumps(payload, ensure_ascii=False)


def log_event(event: str, level: int = logging.INFO, *, error=None, **fields) -> None:
    data = sanitize(fields)
    if error is not None:
        data["error"] = describe_exception(error)
    _logger.log(level, _entry(level, event, data))


class _ForeignFormatter(logging.Formatter):
    """Gives the server's own messages the same shape and sanitizing."""

    def format(self, record: logging.LogRecord) -> str:
        if record.name == LOGGER_NAME:
            return record.getMessage()  # already sanitized JSON
        fields = {
            "logger": record.name,
            "message": sanitize(record.getMessage(), _MAX_ERROR),
        }
        if record.exc_info and record.exc_info[1] is not None:
            fields["error"] = describe_exception(record.exc_info[1])
        return _entry(record.levelno, "server", fields)


class _StderrHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        # sys.stderr is looked up on each write, so redirections are honoured.
        print(self.format(record), file=sys.stderr, flush=True)


_handler = _StderrHandler()
_handler.setFormatter(_ForeignFormatter())


def configure_logging(level: str) -> None:
    _logger.setLevel(level)
    if _handler not in _logger.handlers:
        _logger.addHandler(_handler)
    for name in ("uvicorn", "uvicorn.error"):
        server = logging.getLogger(name)
        server.handlers = [_handler]
        server.propagate = False
    # Its lines include query strings, which may carry personal data. The
    # application writes its own request log instead.
    logging.getLogger("uvicorn.access").disabled = True
