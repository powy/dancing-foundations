"""The Resend adapter against a fake of the provider's API, with no real key and no network (ADR-0065).

Most cases use an httpx mock transport; one runs a real HTTP server on the loopback, so the
address, the headers and the body are checked as they travel.
"""

import asyncio
import json
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
import stamina
from pydantic import SecretStr, ValidationError

from app.core.config import Environment, Settings
from app.core.email_resend.adapter import ATTEMPTS, ResendEmailSender
from app.core.email_transport import (
    Delivered,
    Email,
    EmailSendError,
    Refused,
    SmtpEmailSender,
    create_email_sender,
)

KEY = "re_made_up_key_for_tests"
EMAIL = Email(
    identifier=uuid.UUID("01900000-0000-7000-8000-000000000001"),
    recipient="person@example.org",
    subject="Welcome",
    text="Hello",
    html="<p>Hello</p>",
)


@pytest.fixture(autouse=True)
def no_waiting_between_retries() -> Iterator[None]:
    # The retries happen, immediately: stamina's test mode keeps them and drops the backoff.
    stamina.set_testing(True, attempts=100, cap=True)
    yield
    stamina.set_testing(False)


def sender_for(
    handler: Callable[[httpx.Request], httpx.Response], timeout_seconds: float = 5.0
) -> ResendEmailSender:
    return ResendEmailSender(
        api_key=KEY,
        base_url="https://provider.test",
        from_address="noreply@dancing.test",
        timeout_seconds=timeout_seconds,
        transport=httpx.MockTransport(handler),
    )


def send(sender: ResendEmailSender) -> Delivered | Refused:
    return asyncio.run(sender.send(EMAIL))


def test_a_send_posts_the_message_with_the_key_and_an_idempotency_key() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "provider-id"})

    assert send(sender_for(handle)) == Delivered()

    (request,) = seen
    assert (request.method, str(request.url)) == ("POST", "https://provider.test/emails")
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert request.headers["Idempotency-Key"] == str(EMAIL.identifier)
    assert json.loads(request.content) == {
        "from": "noreply@dancing.test",
        "to": ["person@example.org"],
        "subject": "Welcome",
        "text": "Hello",
        "html": "<p>Hello</p>",
    }


def test_a_text_only_message_has_no_html_part() -> None:
    bodies: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "x"})

    text_only = Email(**{**EMAIL.__dict__, "html": None})
    assert asyncio.run(sender_for(handle).send(text_only)) == Delivered()
    assert "html" not in bodies[0]


@pytest.mark.parametrize("status", [400, 422])
def test_a_refusal_of_the_message_is_an_outcome_not_an_error(status: int) -> None:
    calls: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, json={"message": "the address person@example.org is bad"})

    assert send(sender_for(handle)) == Refused()
    assert calls == [1]


@pytest.mark.parametrize("status", [401, 403, 404, 409, 429])
def test_an_answer_that_is_not_a_verdict_on_the_message_raises_and_is_not_retried_here(
    status: int,
) -> None:
    calls: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, json={"message": "person@example.org"})

    with pytest.raises(EmailSendError) as raised:
        send(sender_for(handle))

    assert calls == [1]
    assert "person@example.org" not in str(raised.value)


def test_a_temporary_failure_is_retried_a_bounded_number_of_times_then_succeeds() -> None:
    answers = iter([503, 502, 200])
    calls: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(next(answers), json={"id": "x"})

    assert send(sender_for(handle)) == Delivered()
    assert len(calls) == ATTEMPTS


def test_a_provider_that_stays_down_ends_in_an_error_after_the_attempts() -> None:
    calls: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(EmailSendError, match="503"):
        send(sender_for(handle))

    assert len(calls) == ATTEMPTS


def test_a_network_failure_is_retried_and_names_only_its_type() -> None:
    calls: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        message = "could not reach person@example.org"
        raise httpx.ConnectError(message)

    with pytest.raises(EmailSendError, match="ConnectError") as raised:
        send(sender_for(handle))

    assert len(calls) == ATTEMPTS
    assert "person@example.org" not in str(raised.value)


def test_a_timeout_of_one_call_is_an_error() -> None:
    calls: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        message = "slow"
        raise httpx.ReadTimeout(message)

    with pytest.raises(EmailSendError, match="ReadTimeout"):
        send(sender_for(handle))

    assert len(calls) == ATTEMPTS


def test_a_422_about_our_own_sender_address_is_an_error_not_a_refusal() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"name": "invalid_from_address", "message": "x"})

    with pytest.raises(EmailSendError, match="422"):
        send(sender_for(handle))


def test_a_provider_that_drips_is_abandoned_at_the_total_deadline() -> None:
    async def handle(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(200)

    sender = ResendEmailSender(
        api_key=KEY,
        base_url="https://provider.test",
        from_address="noreply@dancing.test",
        timeout_seconds=0.05,
        transport=httpx.MockTransport(handle),
    )
    started = time.monotonic()

    with pytest.raises(EmailSendError, match="too long"):
        send(sender)

    assert time.monotonic() - started < 5


def test_the_sender_does_not_show_the_key() -> None:
    assert KEY not in repr(sender_for(lambda request: httpx.Response(200)))


class FakeProvider(BaseHTTPRequestHandler):
    """A fake of the provider's API on the loopback: records each request, answers as told."""

    requests: list[tuple[str, dict[str, str], bytes]] = []
    answers: list[int] = []

    def do_POST(self) -> None:  # noqa: N802 - the name http.server looks for
        body = self.rfile.read(int(self.headers["Content-Length"]))
        FakeProvider.requests.append((self.path, dict(self.headers), body))
        status = FakeProvider.answers.pop(0)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"id": "provider-id"}')

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return None


@pytest.fixture
def provider_address() -> Iterator[str]:
    FakeProvider.requests = []
    server = HTTPServer(("127.0.0.1", 0), FakeProvider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_through_a_real_connection_a_send_is_retried_with_the_same_idempotency_key(
    provider_address: str,
) -> None:
    FakeProvider.answers = [503, 200]
    settings = Settings(
        environment=Environment.TEST,
        email_provider="resend",
        email_resend_api_key=SecretStr(KEY),
        email_resend_base_url=provider_address,
        email_from_address="noreply@dancing.test",
    )

    assert asyncio.run(create_email_sender(settings).send(EMAIL)) == Delivered()

    assert [path for path, _, _ in FakeProvider.requests] == ["/emails", "/emails"]
    keys = {headers["Idempotency-Key"] for _, headers, _ in FakeProvider.requests}
    assert keys == {str(EMAIL.identifier)}
    assert all(
        headers["Authorization"] == f"Bearer {KEY}" for _, headers, _ in FakeProvider.requests
    )


def resend_settings(**changes: object) -> Settings:
    values: dict[str, object] = {
        "environment": Environment.TEST,
        "email_provider": "resend",
        "email_resend_api_key": SecretStr(KEY),
        **changes,
    }
    return Settings(**values)  # type: ignore[arg-type]


def test_resend_chosen_without_a_key_stops_the_start() -> None:
    with pytest.raises(ValidationError, match="APP_EMAIL_RESEND_API_KEY"):
        resend_settings(email_resend_api_key=None)
    with pytest.raises(ValidationError, match="APP_EMAIL_RESEND_API_KEY"):
        resend_settings(email_resend_api_key=SecretStr(""))


def test_no_key_is_needed_when_resend_is_not_chosen() -> None:
    Settings(environment=Environment.PRODUCTION)
    Settings(environment=Environment.TEST, email_smtp_host="localhost")


def test_the_provider_address_is_https_in_production() -> None:
    resend_settings(environment=Environment.PRODUCTION)
    with pytest.raises(ValidationError, match="https"):
        resend_settings(
            environment=Environment.PRODUCTION, email_resend_base_url="http://api.example.org"
        )
    with pytest.raises(ValidationError, match="http or https"):
        resend_settings(email_resend_base_url="ftp://api.example.org")


def test_the_settings_choose_the_adapter() -> None:
    assert isinstance(create_email_sender(resend_settings()), ResendEmailSender)
    assert isinstance(
        create_email_sender(Settings(environment=Environment.TEST, email_smtp_host="localhost")),
        SmtpEmailSender,
    )
    assert KEY not in repr(resend_settings())
