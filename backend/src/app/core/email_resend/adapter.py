"""The one adapter of Resend, the production email provider (ADR-0041, ADR-0065, rule 6).

It makes one call, `POST /emails`, and maps the answer to the transport's vocabulary:

- `2xx`: `Delivered`.
- `400` and `422`: the provider judged this message and refused it for good: `Refused`.
- `429`, `5xx`, a network failure, a timeout: transient, `EmailSendError`. The adapter itself retries
  a network failure and `500`, `502`, `503` and `504` a bounded number of times, inside one total
  deadline. A `429` is not retried here: the sending task's own backoff (5 seconds and more) is the
  wait, so the adapter never hammers a provider that asked for less.
- `401`, `403` and any other answer: the key, the sender's domain or our request is wrong, which
  no retry fixes but a person can: `EmailSendError`, so the task retries, then fails loudly.

Retrying a send is harmless: every call carries the email's identifier as its `Idempotency-Key`,
which Resend honors for 24 hours, so a second attempt after a lost answer sends nothing more.

The key is never logged, and what the provider answered is never copied into an error or a log
line: a message can hold the recipient's address (ADR-0050, ADR-0083). No call runs inside a
transaction (rule 4): the sending task reads, closes, calls, then writes.
"""

import asyncio
import logging
from dataclasses import dataclass, field

import httpx
import stamina

from app.core.email_transport import Delivered, Email, EmailSendError, Refused

logger = logging.getLogger(__name__)

SEND_PATH = "/emails"
ATTEMPTS = 3
# Retried inside the adapter (ADR-0065 rule 4). Not 429: see the module's text.
RETRIED_STATUSES = frozenset({500, 502, 503, 504})
# Statuses where the provider judged the message itself: bad parameters, or a payload that does
# not match an earlier one under the same key.
REFUSED_STATUSES = frozenset({400, 422})
# One call, every attempt and wait together, lasts at most this many times the timeout of one
# request (ADR-0065 rule 3): a provider that drips bytes cannot hold the task.
DEADLINE_FACTOR = 3
MAX_CONNECTIONS = 10


class _TransientError(Exception):
    """An answer that is worth another attempt."""


def _is_transient(error: BaseException) -> bool:
    return isinstance(error, _TransientError | httpx.TransportError)


@dataclass(frozen=True)
class ResendEmailSender:
    """Sends through Resend's API with a client of its own, which lives for one `send`.

    A send is one call of the sending task, so there is no connection to reuse between two of them
    and nothing to close at shutdown: the client is opened and closed around the call.
    """

    api_key: str = field(repr=False)
    base_url: str
    from_address: str
    timeout_seconds: float
    # A test gives its own transport (ADR-0065 rule 8).
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False)

    async def send(self, email: Email) -> Delivered | Refused:
        try:
            async with asyncio.timeout(DEADLINE_FACTOR * self.timeout_seconds):
                return await self._send(email)
        except TimeoutError:
            raise EmailSendError("the email provider took too long") from None

    async def _send(self, email: Email) -> Delivered | Refused:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(self.timeout_seconds),
            limits=httpx.Limits(max_connections=MAX_CONNECTIONS),
            # A redirect would carry the key to an address we did not choose.
            follow_redirects=False,
            transport=self.transport,
        ) as client:
            try:
                response = await self._post(client, email)
            except _TransientError as error:
                raise EmailSendError(str(error)) from None
            except httpx.HTTPError as error:
                # Only the type: a message can hold the address (ADR-0050).
                raise EmailSendError(f"the email provider failed: {type(error).__name__}") from None
        return self._outcome(response.status_code, email)

    @stamina.retry(on=_is_transient, attempts=ATTEMPTS, timeout=None)
    async def _post(self, client: httpx.AsyncClient, email: Email) -> httpx.Response:
        response = await client.post(
            SEND_PATH,
            json=self._body(email),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Idempotency-Key": str(email.identifier),
                "Accept": "application/json",
            },
        )
        if response.status_code in RETRIED_STATUSES:
            raise _TransientError(f"the email provider answered {response.status_code}")
        return response

    def _body(self, email: Email) -> dict[str, object]:
        body: dict[str, object] = {
            "from": self.from_address,
            "to": [email.recipient],
            "subject": email.subject,
            "text": email.text,
            # The same identifier on every attempt, as with SMTP's Message-ID (ADR-0052).
            "headers": {
                "Message-ID": f"<{email.identifier}@{self.from_address.rpartition('@')[2]}>"
            },
        }
        if email.html is not None:
            body["html"] = email.html
        return body

    def _outcome(self, status: int, email: Email) -> Delivered | Refused:
        if 200 <= status < 300:  # noqa: PLR2004 - the HTTP success class
            return Delivered()
        if status in REFUSED_STATUSES:
            logger.warning("the email provider refused email %s for good", email.identifier)
            return Refused()
        if status in {401, 403}:
            logger.error("the email provider refused our key or our sender (%s)", status)
        raise EmailSendError(f"the email provider answered {status}")
