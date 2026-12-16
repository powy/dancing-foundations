"""The request identifier is kept only in a strict format; the access line holds no address."""

import io
import json
import logging
import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.config import Environment, Settings
from app.core.logs import configure_logging
from app.core.request_id import choose_request_id
from app.main import create_app

MARKER = "marker-9f3a"


@pytest.fixture
def traced_client(spans: InMemorySpanExporter) -> TestClient:
    application: FastAPI = create_app(Settings(environment=Environment.TEST))

    @application.get("/items/{item_id}", operation_id="items_read")
    def read_item(item_id: str, token: str = "") -> dict[str, str]:
        logging.getLogger("app.items").info("reading")
        return {"id": item_id}

    return TestClient(application)


@pytest.fixture
def output() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging("INFO", stream)
    yield stream
    root = logging.getLogger()
    for handler in list(root.handlers):
        if handler.get_name() == "app-json":
            root.removeHandler(handler)


def application_lines(output: io.StringIO) -> list[dict[str, str]]:
    """The lines of the application, not those of the test client's own logging."""
    lines = [json.loads(line) for line in output.getvalue().splitlines()]
    return [line for line in lines if line["logger"].startswith("app.")]


@pytest.mark.parametrize(
    "received", ["abcd1234", "0194f6b2-aaaa-7bbb-8ccc-0123456789ab", "A_b-C_d-1"]
)
def test_a_valid_identifier_is_kept(received: str) -> None:
    assert choose_request_id(received, "generated") == received


@pytest.mark.parametrize(
    "received",
    [
        None,
        "",
        "short",
        "x" * 65,
        "has space 1234",
        "line\nbreak123",
        'quote"1234567',
        "né-12345678",
    ],
)
def test_an_identifier_in_a_wrong_format_is_replaced_by_the_servers(received: str | None) -> None:
    assert choose_request_id(received, "generated") == "generated"


def test_a_received_identifier_is_returned_and_logged(
    traced_client: TestClient, output: io.StringIO
) -> None:
    response = traced_client.get("/items/one", headers={"X-Request-ID": "frontend-request-1"})

    assert response.headers["x-request-id"] == "frontend-request-1"
    lines = application_lines(output)
    assert {line["request_id"] for line in lines} == {"frontend-request-1"}
    assert [line["message"] for line in lines] == ["reading", "request"]


def test_an_identifier_in_a_wrong_format_is_replaced_in_the_response_and_the_logs(
    traced_client: TestClient, output: io.StringIO
) -> None:
    response = traced_client.get("/items/one", headers={"X-Request-ID": 'bad"id with spaces'})

    replaced = response.headers["x-request-id"]
    assert uuid.UUID(replaced).version == 7
    assert 'bad"id' not in output.getvalue()
    assert replaced in output.getvalue()


def test_the_access_line_holds_the_route_template_and_no_address_or_query(
    traced_client: TestClient, output: io.StringIO
) -> None:
    traced_client.get(f"/items/{MARKER}?token={MARKER}")
    traced_client.get(f"/no-such-page/{MARKER}")

    access = [
        json.loads(line)
        for line in output.getvalue().splitlines()
        if json.loads(line)["logger"] == "app.access"
    ]
    assert [(line["route"], line["status"]) for line in access] == [
        ("/items/{item_id}", 200),
        ("unmatched", 404),
    ]
    assert MARKER not in output.getvalue()  # the test client's own `httpx` line included


def test_the_span_holds_the_route_template_and_the_request_identifier(
    traced_client: TestClient, spans: InMemorySpanExporter
) -> None:
    traced_client.get(f"/items/{MARKER}?token={MARKER}", headers={"X-Request-ID": "request-abcd"})

    [span] = spans.get_finished_spans()
    assert span.name == "GET /items/{item_id}"
    assert span.attributes is not None
    assert span.attributes["http.route"] == "/items/{item_id}"
    assert span.attributes["app.request_id"] == "request-abcd"
    assert MARKER not in repr(dict(span.attributes))
    assert MARKER not in span.name


def test_an_unhandled_exception_leaves_its_message_out_of_the_span(
    spans: InMemorySpanExporter,
) -> None:
    application = create_app(Settings(environment=Environment.TEST))

    @application.get("/fails", operation_id="items_fail")
    def fails() -> None:
        raise ValueError(f"submitted {MARKER}")

    TestClient(application, raise_server_exceptions=False).get("/fails")

    [span] = spans.get_finished_spans()
    assert MARKER not in repr(span.events)
    assert MARKER not in repr(span.status)
    assert [event.name for event in span.events] == ["exception"]
    assert span.events[0].attributes is not None
    assert span.events[0].attributes["exception.type"] == "ValueError"
    assert "fails" in str(span.events[0].attributes["exception.stacktrace"])


def test_the_span_holds_neither_the_address_nor_the_client(
    traced_client: TestClient, spans: InMemorySpanExporter
) -> None:
    traced_client.get("/items/one", headers={"User-Agent": MARKER})

    [span] = spans.get_finished_spans()
    assert MARKER not in repr(dict(span.attributes or {}))
    assert "testclient" not in repr(dict(span.attributes or {}))
