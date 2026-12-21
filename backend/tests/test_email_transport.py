"""The email transport and the outbox's inputs, with no server and no database (ADR-0020, ADR-0041)."""

import asyncio
import smtplib
import uuid
from types import TracebackType
from typing import Self

import pytest
from procrastinate import RetryStrategy
from procrastinate.jobs import Job
from pydantic import ValidationError

from app.core.config import Environment, Settings
from app.core.email_transport import (
    Delivered,
    Email,
    EmailNotConfiguredError,
    EmailSendError,
    Refused,
    SmtpEmailSender,
    build_message,
    create_email_sender,
)
from app.platform.email.api import EmailToSend
from app.platform.email.tasks import BACKOFF_BASE_SECONDS, RETRIES

EMAIL = Email(
    identifier=uuid.UUID("01900000-0000-7000-8000-000000000001"),
    recipient="person@example.org",
    subject="Welcome",
    text="Hello",
    html="<p>Hello</p>",
)


def test_the_message_has_both_versions_and_a_stable_message_id() -> None:
    message = build_message(EMAIL, from_address="noreply@dancing.test")

    assert message["To"] == "person@example.org"
    assert message["Message-ID"] == f"<{EMAIL.identifier}@dancing.test>"
    assert message.get_body(("plain",)).get_content().strip() == "Hello"  # type: ignore[union-attr]
    assert message.get_body(("html",)).get_content().strip() == "<p>Hello</p>"  # type: ignore[union-attr]


def test_a_line_break_cannot_add_a_header() -> None:
    forged = Email(**{**EMAIL.__dict__, "subject": "Hi\r\nBcc: someone@example.org"})

    with pytest.raises(ValueError, match="linefeed|newline|line break"):
        build_message(forged, from_address="noreply@dancing.test")


@pytest.mark.parametrize(
    "recipient",
    [
        "not-an-address",
        "a@b",
        "a(@example.org",
        "a b@example.org",
        "a@example.org,b@example.org",
        "<a@b.org>",
    ],
)
def test_an_address_that_is_not_one_is_refused(recipient: str) -> None:
    with pytest.raises(ValidationError):
        EmailToSend(recipient=recipient, subject="Hi", text="Hello")


def test_a_subject_is_one_line_and_a_body_is_not_empty() -> None:
    with pytest.raises(ValidationError):
        EmailToSend(recipient="a@example.org", subject="Hi\nBcc: x@example.org", text="Hello")
    with pytest.raises(ValidationError):
        EmailToSend(recipient="a@example.org", subject="Hi", text="")


class FakeSmtp:
    """Stands for `smtplib.SMTP`: raises what the test gives it when a message is sent."""

    failure: Exception | None = None

    def __init__(self, host: str, port: int, timeout: float) -> None:
        assert (host, port, timeout) == ("mail.test", 25, 3.0)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        return None

    quit_failure: Exception | None = None

    def quit(self) -> None:
        if FakeSmtp.quit_failure is not None:
            raise FakeSmtp.quit_failure

    def close(self) -> None:
        return None

    def send_message(self, message: object) -> None:
        if FakeSmtp.failure is not None:
            raise FakeSmtp.failure


def send_with(monkeypatch: pytest.MonkeyPatch, failure: Exception | None) -> Delivered | Refused:
    FakeSmtp.failure = failure
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    sender = SmtpEmailSender("mail.test", 25, "noreply@dancing.test", 3.0)
    return asyncio.run(sender.send(EMAIL))


def test_a_server_that_takes_the_message_delivers(monkeypatch: pytest.MonkeyPatch) -> None:
    assert send_with(monkeypatch, None) == Delivered()


def test_a_permanent_refusal_is_an_outcome_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = smtplib.SMTPRecipientsRefused({"person@example.org": (550, b"no such user")})

    assert send_with(monkeypatch, refused) == Refused()
    assert send_with(monkeypatch, smtplib.SMTPDataError(554, b"rejected")) == Refused()


@pytest.mark.parametrize(
    "failure",
    [
        smtplib.SMTPResponseException(451, b"try later"),
        smtplib.SMTPRecipientsRefused({"person@example.org": (450, b"mailbox busy")}),
        smtplib.SMTPSenderRefused(553, b"sender not allowed", "noreply@localhost"),
        smtplib.SMTPConnectError(554, b"no service"),
        smtplib.SMTPServerDisconnected("gone"),
        ConnectionRefusedError("down"),
        TimeoutError("slow"),
    ],
)
def test_a_server_that_may_recover_raises_so_the_job_is_retried(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    with pytest.raises(EmailSendError) as raised:
        send_with(monkeypatch, failure)

    assert "person@example.org" not in str(raised.value)


def test_a_failed_goodbye_after_the_message_was_taken_still_delivers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeSmtp.quit_failure = smtplib.SMTPResponseException(554, b"odd goodbye")
    try:
        assert send_with(monkeypatch, None) == Delivered()
    finally:
        FakeSmtp.quit_failure = None


def test_plain_smtp_is_refused_in_production() -> None:
    with pytest.raises(EmailNotConfiguredError):
        create_email_sender(
            Settings(environment=Environment.PRODUCTION, email_smtp_host="mail.test")
        )
    assert create_email_sender(Settings(environment=Environment.TEST, email_smtp_host="mail.test"))


def test_no_mail_server_is_an_error_not_a_silent_drop() -> None:
    with pytest.raises(EmailNotConfiguredError):
        create_email_sender(Settings(email_smtp_host=None))


def test_the_last_attempt_is_the_one_the_queue_does_not_retry() -> None:
    # `register_handler` calls an attempt the last when the earlier ones reach `RETRIES`; the
    # queue's own decision must agree, or a failed row would be left queued forever.
    strategy = RetryStrategy(max_attempts=RETRIES, exponential_wait=BACKOFF_BASE_SECONDS)

    def retried(earlier_attempts: int) -> bool:
        job = Job(
            id=1,
            queue="default",
            lock=None,
            queueing_lock=None,
            task_name="t",
            attempts=earlier_attempts,
        )
        return strategy.get_retry_decision(exception=RuntimeError(), job=job) is not None

    assert [retried(attempts) for attempts in range(RETRIES + 1)] == [True] * RETRIES + [False]
