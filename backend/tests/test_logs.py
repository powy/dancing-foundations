"""Logs are JSON, correlated with the request and the open span, and redacted (ADR-0050)."""

import io
import json
import logging
import re
from collections.abc import Iterator

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.logs import JsonFormatter, configure_logging
from app.core.redaction import REDACTED
from app.core.request_id import current_request_id

SECRET = "hunter2-marker"  # noqa: S105


@pytest.fixture
def output() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging("DEBUG", stream)
    yield stream
    root = logging.getLogger()
    for handler in list(root.handlers):
        if handler.get_name() == "app-json":
            root.removeHandler(handler)


def lines(output: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in output.getvalue().splitlines()]


def test_a_line_is_one_json_object_with_an_rfc_3339_instant(output: io.StringIO) -> None:
    logging.getLogger("app.test").info("created %s", "one", extra={"item_count": 3})

    [line] = lines(output)
    assert line["message"] == "created one"
    assert line["level"] == "INFO"
    assert line["logger"] == "app.test"
    assert line["item_count"] == 3
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", str(line["timestamp"]))


def test_a_line_carries_the_identifiers_of_the_span_that_was_open(
    output: io.StringIO, spans: InMemorySpanExporter
) -> None:
    tracer = trace.get_tracer("test")
    token = current_request_id.set("request-0001")
    try:
        with tracer.start_as_current_span("work") as span:
            logging.getLogger("app.test").info("inside")
            context = span.get_span_context()
        logging.getLogger("app.test").info("outside")
    finally:
        current_request_id.reset(token)

    inside, outside = lines(output)
    assert inside["trace_id"] == format(context.trace_id, "032x")
    assert inside["span_id"] == format(context.span_id, "016x")
    assert inside["request_id"] == "request-0001"
    assert outside["trace_id"] is None
    assert outside["span_id"] is None


def test_the_identifier_keys_are_null_outside_a_request_and_a_span(output: io.StringIO) -> None:
    logging.getLogger("app.test").info("alone")

    [line] = lines(output)
    assert line["request_id"] is None
    assert line["trace_id"] is None
    assert line["span_id"] is None


def test_a_known_secret_key_is_redacted_by_the_configured_logging(output: io.StringIO) -> None:
    logging.getLogger("app.test").info(
        "login", extra={"password": SECRET, "details": {"api_key": SECRET}}
    )

    assert SECRET not in output.getvalue()
    [line] = lines(output)
    assert line["password"] == REDACTED


def test_without_the_filter_the_same_secret_key_is_written() -> None:
    # The fault the filter prevents: the formatter alone keeps what it is given.
    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, "login", None, None)
    record.password = SECRET

    assert SECRET in JsonFormatter().format(record)


def test_a_secret_inside_a_message_is_redacted(output: io.StringIO) -> None:
    logging.getLogger("app.test").warning("failed with token=%s", SECRET)

    assert SECRET not in output.getvalue()


def test_an_exception_is_written_without_its_message(output: io.StringIO) -> None:
    try:
        raise ValueError(f"bad value {SECRET}")  # noqa: TRY301
    except ValueError:
        logging.getLogger("app.test").exception("failed")

    [line] = lines(output)
    assert line["exception"]["type"] == "ValueError"  # type: ignore[index]
    assert "test_logs.py" in line["exception"]["stack"]  # type: ignore[index]
    assert SECRET not in output.getvalue()


def test_configuring_twice_leaves_one_handler(output: io.StringIO) -> None:
    configure_logging("INFO", output)

    logging.getLogger("app.test").info("once")

    assert len(lines(output)) == 1


def test_the_address_of_an_outgoing_call_is_not_logged_by_the_http_client(
    output: io.StringIO,
) -> None:
    # httpx logs each call's full address at INFO; a signed storage URL is a secret.
    logging.getLogger("httpx").info("HTTP Request: GET https://storage/file?signature=%s", SECRET)

    assert SECRET not in output.getvalue()


def test_a_log_call_whose_arguments_do_not_fit_does_not_raise(output: io.StringIO) -> None:
    logging.getLogger("app.test").info("two %s and %s", "only one")

    assert len(lines(output)) == 1
