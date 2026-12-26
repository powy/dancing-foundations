"""The email transport: how one message leaves the process (ADR-0020, ADR-0041).

`EmailSender` is the one way the application hands an email to a mail server. `SmtpEmailSender`
speaks SMTP, which is what Mailpit receives in development and CI; `core/email_resend/` is the
production provider's adapter (ADR-0041), chosen by `APP_EMAIL_PROVIDER`. Nothing here knows the
database: the outbox that makes sending reliable is `platform/email`.

A message that the server refuses for good is an outcome the caller handles (`Refused`); a
server that cannot be reached, times out or answers with a temporary error raises
`EmailSendError`, which the caller retries (ADR-0091).
"""

import asyncio
import contextlib
import smtplib
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate
from typing import Protocol

from app.core.config import Environment, Settings

PERMANENT_REFUSAL_FIRST_CODE = 500  # SMTP's 5yz replies: the server will never accept it
PERMANENT_REFUSAL_LAST_CODE = 599


@dataclass(frozen=True)
class Email:
    """One message to send. `identifier` names it for good: it is the Message-ID's local part."""

    identifier: uuid.UUID
    recipient: str
    subject: str
    text: str
    html: str | None = None


@dataclass(frozen=True)
class Delivered:
    """The mail server took the message."""


@dataclass(frozen=True)
class Refused:
    """The mail server refused the message for good: sending it again changes nothing."""


class EmailSendError(Exception):
    """The message may be sent again later: the server was unreachable, slow or busy.

    The text never holds an address: it is written to logs.
    """


class EmailNotConfiguredError(EmailSendError):
    """No sender is configured: no SMTP host (`APP_EMAIL_SMTP_HOST`), or no Resend key."""


class EmailSender(Protocol):
    async def send(self, email: Email) -> Delivered | Refused:
        """Hand `email` to the mail server; raise `EmailSendError` when it may be retried."""
        ...


def build_message(email: Email, *, from_address: str) -> EmailMessage:
    """Return the MIME message: a text part, and an HTML alternative when there is one.

    The standard library refuses a line break in a header, so a subject or an address cannot
    add a header of its own.
    """
    message = EmailMessage(policy=SMTP)
    message["From"] = from_address
    message["To"] = email.recipient
    message["Subject"] = email.subject
    message["Date"] = formatdate(localtime=False)
    # The same identifier on every attempt: a duplicate is recognizable (ADR-0052).
    message["Message-ID"] = f"<{email.identifier}@{from_address.rpartition('@')[2]}>"
    message.set_content(email.text)
    if email.html is not None:
        message.add_alternative(email.html, subtype="html")
    return message


@dataclass(frozen=True)
class SmtpEmailSender:
    """Sends over SMTP, without TLS or sign-in: for a local capture server only."""

    host: str
    port: int
    from_address: str
    timeout_seconds: float

    async def send(self, email: Email) -> Delivered | Refused:
        message = build_message(email, from_address=self.from_address)
        # The blocking client runs off the event loop, with a timeout on every socket call.
        return await asyncio.to_thread(self._send_blocking, message)

    def _send_blocking(self, message: EmailMessage) -> Delivered | Refused:
        try:
            client = smtplib.SMTP(self.host, self.port, timeout=self.timeout_seconds)
            try:
                client.send_message(message)
            finally:
                # Once the server has answered the message, a failed goodbye changes nothing.
                with contextlib.suppress(smtplib.SMTPException, OSError):
                    client.quit()
                client.close()
        except smtplib.SMTPRecipientsRefused as error:
            if all(_is_permanent(code) for code, _ in error.recipients.values()):
                return Refused()
            raise EmailSendError("the mail server refused some recipients for now") from None
        except smtplib.SMTPResponseException as error:
            # Only a verdict on this message is final. A refused connection, greeting, sender or
            # sign-in is the server's or our configuration's fault: it is retried, then loud.
            if isinstance(error, smtplib.SMTPDataError) and _is_permanent(error.smtp_code):
                return Refused()
            raise EmailSendError(f"the mail server answered {error.smtp_code}") from None
        except (smtplib.SMTPException, OSError) as error:
            # Only the type: a message can hold the address (ADR-0050).
            raise EmailSendError(f"the mail server failed: {type(error).__name__}") from None
        return Delivered()


def _is_permanent(code: int) -> bool:
    return PERMANENT_REFUSAL_FIRST_CODE <= code <= PERMANENT_REFUSAL_LAST_CODE


def create_email_sender(settings: Settings) -> EmailSender:
    """Return the sender the settings describe.

    `APP_EMAIL_PROVIDER` chooses the adapter: Resend (its key is checked when the settings load), or
    SMTP, which raises `EmailNotConfiguredError` without a host and in production.
    """
    if settings.email_provider == "resend":
        # Imported here: the adapter needs this module's types.
        from app.core.email_resend.adapter import ResendEmailSender  # noqa: PLC0415

        key = settings.email_resend_api_key
        if key is None:
            raise EmailNotConfiguredError("APP_EMAIL_RESEND_API_KEY is not set")
        return ResendEmailSender(
            api_key=key.get_secret_value(),
            base_url=settings.email_resend_base_url,
            from_address=settings.email_from_address,
            timeout_seconds=settings.email_resend_timeout_seconds,
        )
    if settings.email_smtp_host is None:
        raise EmailNotConfiguredError("APP_EMAIL_SMTP_HOST is not set")
    if settings.environment is Environment.PRODUCTION:
        # Plain SMTP would send token links in clear text: production uses the provider's adapter.
        raise EmailNotConfiguredError("plain SMTP is not used in production")
    return SmtpEmailSender(
        host=settings.email_smtp_host,
        port=settings.email_smtp_port,
        from_address=settings.email_from_address,
        timeout_seconds=settings.email_smtp_timeout_seconds,
    )
