"""JSON logs with the request and trace identifiers, through the standard `logging` (ADR-0050).

One line per event. `request_id` comes from the request being handled, `trace_id` and
`span_id` from the span open at that moment, so a line leads to its trace and back. The
redaction filter runs on every record, and an exception is written as its type and its
frames, never its message, which can hold a submitted value (ADR-0083).
"""

import json
import logging
import sys
import traceback
from datetime import UTC, datetime
from typing import IO, override

from opentelemetry import trace

from app.core.redaction import redact_field, redact_text
from app.core.request_id import current_request_id

# The attributes every record has: whatever else is on it was passed with `extra=`.
_STANDARD_ATTRIBUTES = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}

_CONTEXT_FIELDS = ("request_id", "trace_id", "span_id")
# uvicorn's copy of its message with terminal colors: noise in a JSON line.
_DROPPED_FIELDS = frozenset({"color_message"})
_HANDLER_NAME = "app-json"


class ContextFilter(logging.Filter):
    """Put the request identifier and the open span's identifiers on the record."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id.get()
        span_context = trace.get_current_span().get_span_context()
        if span_context.is_valid:
            record.trace_id = format(span_context.trace_id, "032x")
            record.span_id = format(span_context.span_id, "016x")
        else:
            record.trace_id = None
            record.span_id = None
        return True


class RedactionFilter(logging.Filter):
    """Redact the fields passed with `extra=` and the secrets inside the message."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except TypeError, ValueError:
            # A call with arguments that do not fit its format must not fail the request.
            message = f"{record.msg} [log arguments dropped: they do not fit the message]"
        record.msg = redact_text(message)
        record.args = None
        for name in set(record.__dict__) - _STANDARD_ATTRIBUTES - set(_CONTEXT_FIELDS):
            record.__dict__[name] = redact_field(name, record.__dict__[name])
        return True


def format_instant(created: float) -> str:
    """RFC 3339 in UTC with six fractional digits (ADR-0063)."""
    return datetime.fromtimestamp(created, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class JsonFormatter(logging.Formatter):
    @override
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "timestamp": format_instant(record.created),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Always present, `null` when there is no request or span: a reader of the line, and
        # `contract/settings.md`, can rely on the keys (CTR-R20).
        for name in _CONTEXT_FIELDS:
            line[name] = getattr(record, name, None)
        for name, value in record.__dict__.items():
            if name in _STANDARD_ATTRIBUTES or name in _CONTEXT_FIELDS or name in _DROPPED_FIELDS:
                continue
            line.setdefault(name, value)
        if record.exc_info and record.exc_info[1] is not None:
            line["exception"] = {
                "type": type(record.exc_info[1]).__qualname__,
                "stack": "".join(
                    traceback.TracebackException.from_exception(record.exc_info[1]).stack.format()
                ),
            }
        return json.dumps(line, default=str, ensure_ascii=False)


def configure_logging(level: str, stream: IO[str] | None = None) -> None:
    """Send every log of the process to `stream` (standard error) as JSON lines.

    Replaces the handler this function installed before, so calling it twice leaves one.
    """
    root = logging.getLogger()
    for handler in [h for h in root.handlers if h.get_name() == _HANDLER_NAME]:
        root.removeHandler(handler)
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(ContextFilter())
    handler.addFilter(RedactionFilter())
    root.addHandler(handler)
    root.setLevel(level)
    # httpx writes the full address of each call at INFO, and a signed storage URL is a secret
    # (ADR-0050). An adapter that logs a call logs its own line.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(max(logging.WARNING, root.level))
