"""The task that sends one outbox email (ADR-0041, ADR-0052).

Idempotent: a job for a row that is no longer `queued` does nothing, so a second run after a
retry or a crash sends nothing more. The one case it cannot prevent is a crash between the mail
server's acceptance and the row's update: the retry then sends the same message again, with the
same Message-ID, which is the duplicate ADR-0052 accepts for a server with no idempotency key.

No transaction is open while the mail server is called (rule 4): read, close, send, then open a
second block to write.
"""

import asyncio
import datetime as dt
import logging
import uuid
from collections.abc import Callable
from typing import assert_never

from pydantic import BaseModel, ConfigDict
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.config import load_settings
from app.core.database import create_database_engine, create_session_factory
from app.core.email_transport import (
    Delivered,
    Email,
    EmailSender,
    Refused,
    create_email_sender,
)
from app.platform.email.models import FAILED, QUEUED, SENT, EmailOutbox
from app.platform.tasks.api import TaskDefinition, TaskRun, register_task

logger = logging.getLogger(__name__)

# Four retries after the first attempt, waiting 5, 25, 125 then 625 seconds: about 13 minutes,
# long enough for a mail server to come back, short enough to end as a failure someone sees.
RETRIES = 4
BACKOFF_BASE_SECONDS = 5


class SendEmailArguments(BaseModel):
    """The job carries the row's identifier only: the address and the content stay in the table."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    email_id: uuid.UUID


SEND_EMAIL = TaskDefinition(name="platform.email.send", arguments=SendEmailArguments)


async def read_pending(
    session_factory: async_sessionmaker[AsyncSession], email_id: uuid.UUID
) -> Email | None:
    """Return the email to send, or None when the row is gone or already final."""
    async with session_factory() as session, session.begin():
        row = await session.get(EmailOutbox, email_id)
    if row is None or row.status != QUEUED or row.subject is None or row.text_body is None:
        return None
    return Email(
        identifier=row.id,
        recipient=row.recipient,
        subject=row.subject,
        text=row.text_body,
        html=row.html_body,
    )


async def finish(
    session_factory: async_sessionmaker[AsyncSession],
    email_id: uuid.UUID,
    status: str,
    now: dt.datetime,
) -> None:
    """End the row with `status` and clear its content, in one atomic statement.

    The status condition makes a second run's write harmless (rule 5).
    """
    statement = (
        update(EmailOutbox)
        .where(EmailOutbox.id == email_id, EmailOutbox.status == QUEUED)
        .values(status=status, finished_at=now, subject=None, text_body=None, html_body=None)
    )
    async with session_factory() as session, session.begin():
        await session.execute(statement)


async def deliver(
    session_factory: async_sessionmaker[AsyncSession],
    create_sender: Callable[[], EmailSender],
    email_id: uuid.UUID,
    *,
    is_last_attempt: bool,
    now: dt.datetime,
) -> None:
    """Send the row `email_id` once and record the result; raise `EmailSendError` to be retried."""
    final_status: str | None = None  # None until the mail server's answer is known
    try:
        email = await read_pending(session_factory, email_id)
        if email is None:
            return
        try:
            outcome = await create_sender().send(email)
        except Exception:
            # Any failure of the last attempt is final, whatever its kind (no server configured, a
            # message that cannot be built): the row ends and its content goes with it.
            if is_last_attempt:
                await finish(session_factory, email_id, FAILED, now)
            raise
        match outcome:
            case Delivered():
                final_status = SENT
            case Refused():
                logger.warning("the mail server refused email %s for good", email_id)
                final_status = FAILED
            case _:
                assert_never(outcome)
        await finish(session_factory, email_id, final_status, now)
    except asyncio.CancelledError:
        # Aborted (ADR-0080): the library retries an aborted job like a failed one while attempts
        # remain (ADR-0211), so the row ends only when the server's answer is known (a retry would
        # send the email again) or the attempt is the last. An SMTP call runs in a thread the abort
        # does not stop: a last email can end `failed` here and still be delivered. The write is
        # shielded from the cancellation that is under way.
        if final_status is not None or is_last_attempt:
            await asyncio.shield(finish(session_factory, email_id, final_status or FAILED, now))
        raise


async def send_outbox_email(arguments: SendEmailArguments, run: TaskRun) -> None:
    """The task body: its own engine for the run, closed before it ends."""
    settings = load_settings()
    engine = create_database_engine(settings)
    try:
        await deliver(
            create_session_factory(engine),
            lambda: create_email_sender(settings),
            arguments.email_id,
            is_last_attempt=run.is_last_attempt,
            now=utc_now(),
        )
    finally:
        await engine.dispose()


async def give_up_email(arguments: SendEmailArguments) -> None:
    """End the row of an email whose worker died on the last attempt; a final row stays as it is."""
    engine = create_database_engine(load_settings())
    try:
        await finish(create_session_factory(engine), arguments.email_id, FAILED, utc_now())
    finally:
        await engine.dispose()


register_task(
    SEND_EMAIL,
    send_outbox_email,
    retries=RETRIES,
    backoff_base_seconds=BACKOFF_BASE_SECONDS,
    give_up=give_up_email,
    no_retry_reason=(
        "a failed email cannot be sent again: its content is erased when the failure is recorded; "
        "the person asks again, or whoever invited them sends the invitation again"
    ),
)
