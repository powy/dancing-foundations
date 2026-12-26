"""Queue an email in the caller's transaction (ADR-0041, ADR-0052).

Every email the application sends goes through `queue_email`: it writes the outbox row and the
job that sends it on the caller's session, so both commit or roll back with the business change
that asks for the email. A worker sends it after the commit; a rolled-back request sends nothing.
Importing this module registers the sending task, so every process that imports it, the worker
included, can run it.

It also exports what the provider's delivery events do (`apply_delivery_event`, `HANDLED_DELIVERY_EVENTS`) and the
mark of an undeliverable address they write (`undeliverable_mark`, which the profile page will
read; `delete_marks_of_account`, which the account's deletion calls).
"""

import re
import uuid
from dataclasses import dataclass
from html import escape
from typing import Annotated, assert_never

from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.email.backlog import OutboxBacklog, outbox_backlog
from app.platform.email.deliverability import (
    HANDLED_DELIVERY_EVENTS,
    UndeliverableMark,
    apply_delivery_event,
    delete_marks_of_account,
    undeliverable_mark,
)
from app.platform.email.models import QUEUED, EmailOutbox
from app.platform.email.tasks import SEND_EMAIL, SendEmailArguments
from app.platform.tasks.api import AlreadyQueued, Enqueued, enqueue

__all__ = [
    "HANDLED_DELIVERY_EVENTS",
    "EmailToSend",
    "Layout",
    "OutboxBacklog",
    "UndeliverableMark",
    "apply_delivery_event",
    "delete_marks_of_account",
    "is_sendable_address",
    "layout_message",
    "outbox_backlog",
    "queue_email",
    "undeliverable_mark",
]

# One address, no space, no angle bracket, no line break: a header is never built from more.
ADDRESS = r"\A[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+\z"
MAX_ADDRESS_LENGTH = 254
MAX_SUBJECT_LENGTH = 200
# A subject is one line: a line break would end the header.
SUBJECT = r"\A[^\r\n]+\z"


def is_sendable_address(address: str) -> bool:
    """Whether the outbox accepts `address` as a recipient: one plain ASCII address."""
    return len(address) <= MAX_ADDRESS_LENGTH and re.fullmatch(ADDRESS, address) is not None


class EmailToSend(BaseModel):
    """What a caller asks for: the recipient, the subject and the two versions of the body."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    recipient: Annotated[str, StringConstraints(pattern=ADDRESS, max_length=MAX_ADDRESS_LENGTH)]
    subject: Annotated[
        str,
        StringConstraints(pattern=SUBJECT, max_length=MAX_SUBJECT_LENGTH, strip_whitespace=True),
    ]
    text: Annotated[str, StringConstraints(min_length=1)]
    html: str | None = None


@dataclass(frozen=True)
class Layout:
    """The parts of one email: a subject, a line, a link, closing lines and the footer.

    The texts come from the shared catalogs of `contract/emails/` (ADR-0076); only the arrangement
    is here, shared by the emails of this backend.
    """

    subject: str
    before_link: str
    link: str
    after_link: tuple[str, ...]
    footer: str


def layout_message(recipient: str, layout: Layout) -> EmailToSend:
    """The message for `recipient`, in plain text and in HTML, every value escaped in the HTML."""
    text = "\n\n".join(
        [layout.before_link, layout.link, *layout.after_link, f"-- \n{layout.footer}"]
    )
    html = "".join(
        [
            f"<p>{escape(layout.before_link)}</p>",
            f'<p><a href="{escape(layout.link, quote=True)}">{escape(layout.link)}</a></p>',
            *(f"<p>{escape(line)}</p>" for line in layout.after_link),
            f"<p><small>{escape(layout.footer)}</small></p>",
        ]
    )
    return EmailToSend(recipient=recipient, subject=layout.subject, text=text, html=html)


async def queue_email(session: AsyncSession, email: EmailToSend) -> uuid.UUID:
    """Write the email's row and its sending job on `session`; return the row's identifier.

    Never commits: the caller owns the transaction. The email leaves only after it commits.
    """
    email_id = new_identifier()
    session.add(
        EmailOutbox(
            id=email_id,
            recipient=email.recipient,
            subject=email.subject,
            text_body=email.text,
            html_body=email.html,
            status=QUEUED,
        )
    )
    # The row is written before the job, so a job never points at a row that does not exist.
    await session.flush()
    outcome = await enqueue(session, SEND_EMAIL, SendEmailArguments(email_id=email_id))
    match outcome:
        case Enqueued():
            return email_id
        case AlreadyQueued():
            # No queueing key is given, so this cannot happen: it would be a bug.
            raise RuntimeError("the email's job was refused for a queueing key it does not have")
        case _:
            assert_never(outcome)
