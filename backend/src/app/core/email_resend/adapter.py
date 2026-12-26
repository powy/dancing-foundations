"""The one adapter of Resend, the production email provider (ADR-0041, ADR-0065, rule 6).

It makes one call, `POST /emails`, and maps the answer to the transport's vocabulary:

- `2xx`: `Delivered`.
- `400` and `422`: the provider judged this message and refused it for good: `Refused`, unless the
  `422` names our own sender address (`invalid_from_address`), which raises.
- `429`, `5xx`, a network failure, a timeout: transient, `EmailSendError`. The adapter itself retries
  a network failure and `500`, `502`, `503` and `504` a bounded number of times, inside one total
  deadline. A `429` is not retried here: the sending task's own backoff (5 seconds and more) is the
  wait, so the adapter never hammers a provider that asked for less.
- `401`, `403`, `409` and any other answer: the key, the sender's domain or our request is wrong, which
  no retry fixes but a person can: `EmailSendError`, so the task retries, then fails loudly.

Retrying a send is harmless: every call carries the email's identifier as its `Idempotency-Key`,
which Resend honors for 24 hours, so a second attempt after a lost answer sends nothing more.

The key is never logged, and what the provider answered is never copied into an error or a log
line: a message can hold the recipient's address (ADR-0050, ADR-0083). No call runs inside a
transaction (rule 4): the sending task reads, closes, calls, then writes.
"""

import asyncio
from dataclasses import dataclass, field

import httpx
import stamina

from app.core.email_transport import Delivered, Email, EmailSendError, Refused

SEND_PATH = "/emails"
ATTEMPTS = 3
# Retried inside the adapter (ADR-0065 rule 4). Not 429: see the module's text.
RETRIED_STATUSES = frozenset({500, 502, 503, 504})
# Statuses where the provider judged the message itself: bad parameters. A `409` (the same key
# in use, or reused with another payload) is not a verdict: it raises and the task tries again.
REFUSED_STATUSES = frozenset({400, 422})
# A `422` that names our own configuration, not the message: it raises, so it is retried and then
# fails loudly instead of ending every email as refused.
CONFIGURATION_ERRORS = frozenset({"invalid_from_address"})
# One call, every attempt and wait together, lasts at most this many times the timeout of one
# request (ADR-0065 rule 3): a provider that drips bytes cannot hold the task.
DEADLINE_FACTOR = 3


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
        return _outcome(response)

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
        }
        if email.html is not None:
            body["html"] = email.html
        return body


def _outcome(response: httpx.Response) -> Delivered | Refused:
    if response.is_success:
        return Delivered()
    if (
        response.status_code in REFUSED_STATUSES
        and _error_name(response) not in CONFIGURATION_ERRORS
    ):
        return Refused()
    # Only the status: what the provider wrote can hold the address (ADR-0050, ADR-0083).
    raise EmailSendError(f"the email provider answered {response.status_code}")


def _error_name(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    name = body.get("name") if isinstance(body, dict) else None
    return name if isinstance(name, str) else None
