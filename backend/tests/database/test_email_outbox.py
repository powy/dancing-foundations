"""The email outbox on a real database: written with the business change, ended once (ADR-0041)."""

import asyncio
import datetime as dt
import uuid
from dataclasses import dataclass, field

import pytest
import sqlalchemy as sa
from database_access import business_session, engine_for, owner_query
from database_server import ClonedDatabase

from app.core.database import create_session_factory
from app.core.email_transport import (
    Delivered,
    Email,
    EmailNotConfiguredError,
    EmailSendError,
    Refused,
)
from app.platform.email.api import EmailToSend, queue_email
from app.platform.email.tasks import deliver

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

NOW = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.UTC)
MESSAGE = EmailToSend(
    recipient="person@example.org",
    subject="Your link",
    text="https://example.org/t/secret",
    html="<p>x</p>",
)


@dataclass
class FakeSender:
    """Answers with what it is given and remembers what it was asked to send."""

    answer: Delivered | Refused | EmailSendError = field(default_factory=Delivered)
    sent: list[Email] = field(default_factory=list)

    async def send(self, email: Email) -> Delivered | Refused:
        self.sent.append(email)
        if isinstance(self.answer, EmailSendError):
            raise self.answer
        return self.answer


def count(database: ClonedDatabase, table: str) -> int:
    ((total,),) = owner_query(database, f"SELECT count(*) FROM {table}")  # noqa: S608
    return int(str(total))


def outbox_rows(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT status, subject, text_body, html_body, finished_at IS NOT NULL, recipient"
        " FROM email_outbox",
    )


def queue_and_commit(database: ClonedDatabase) -> uuid.UUID:
    async def scenario() -> uuid.UUID:
        async with business_session(database) as session:
            email_id = await queue_email(session, MESSAGE)
            await session.commit()
            return email_id

    return asyncio.run(scenario())


def run_delivery(
    database: ClonedDatabase, sender: FakeSender, email_id: uuid.UUID, *, last: bool = False
) -> None:
    async def scenario() -> None:
        engine = engine_for(database)
        try:
            await deliver(
                create_session_factory(engine),
                lambda: sender,
                email_id,
                is_last_attempt=last,
                now=NOW,
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_rolling_back_leaves_no_email_and_no_job(cloned_database: ClonedDatabase) -> None:
    async def scenario() -> None:
        async with business_session(cloned_database) as session:
            await queue_email(session, MESSAGE)
            await session.rollback()

    asyncio.run(scenario())

    assert count(cloned_database, "email_outbox") == 0
    assert count(cloned_database, "procrastinate_jobs") == 0


def test_committing_leaves_one_queued_email_and_one_job_that_carries_only_its_identifier(
    cloned_database: ClonedDatabase,
) -> None:
    async def scenario() -> tuple[int, int]:
        async with business_session(cloned_database) as session:
            await queue_email(session, MESSAGE)
            before = (
                count(cloned_database, "email_outbox"),
                count(cloned_database, "procrastinate_jobs"),
            )
            await session.commit()
            return before

    assert asyncio.run(scenario()) == (0, 0)
    ((status, recipient),) = owner_query(
        cloned_database, "SELECT status, recipient FROM email_outbox"
    )
    assert (status, recipient) == ("queued", "person@example.org")
    ((task_name, args),) = owner_query(
        cloned_database, "SELECT task_name, args::text FROM procrastinate_jobs"
    )
    assert task_name == "platform.email.send"
    assert "example.org" not in str(args)
    assert "secret" not in str(args)


def test_a_delivered_email_is_sent_once_and_its_content_is_cleared(
    cloned_database: ClonedDatabase,
) -> None:
    email_id = queue_and_commit(cloned_database)
    sender = FakeSender()

    run_delivery(cloned_database, sender, email_id)
    run_delivery(cloned_database, sender, email_id)  # the job runs again: a retry, a crash

    assert [email.recipient for email in sender.sent] == ["person@example.org"]
    assert sender.sent[0].identifier == email_id
    assert outbox_rows(cloned_database) == [("sent", None, None, None, True, "person@example.org")]


def test_a_refusal_for_good_ends_the_row_without_a_retry(cloned_database: ClonedDatabase) -> None:
    email_id = queue_and_commit(cloned_database)

    run_delivery(cloned_database, FakeSender(answer=Refused()), email_id)

    assert outbox_rows(cloned_database) == [
        ("failed", None, None, None, True, "person@example.org")
    ]


def test_a_temporary_failure_raises_and_keeps_the_email_queued_until_the_last_attempt(
    cloned_database: ClonedDatabase,
) -> None:
    email_id = queue_and_commit(cloned_database)
    sender = FakeSender(answer=EmailSendError("down"))

    with pytest.raises(EmailSendError):
        run_delivery(cloned_database, sender, email_id)
    (queued,) = outbox_rows(cloned_database)
    assert queued[:4] == ("queued", "Your link", "https://example.org/t/secret", "<p>x</p>")

    with pytest.raises(EmailSendError):
        run_delivery(cloned_database, sender, email_id, last=True)
    assert outbox_rows(cloned_database) == [
        ("failed", None, None, None, True, "person@example.org")
    ]


def test_a_row_for_an_unknown_email_sends_nothing(cloned_database: ClonedDatabase) -> None:
    sender = FakeSender()

    run_delivery(cloned_database, sender, uuid.UUID("01900000-0000-7000-8000-00000000dead"))

    assert sender.sent == []


def test_the_database_refuses_a_final_row_that_keeps_its_content(
    cloned_database: ClonedDatabase,
) -> None:
    queue_and_commit(cloned_database)

    with pytest.raises(sa.exc.IntegrityError, match="final_row_has_no_content"):
        owner_query(cloned_database, "UPDATE email_outbox SET status = 'sent', finished_at = now()")


def test_the_application_role_cannot_delete_a_row(cloned_database: ClonedDatabase) -> None:
    queue_and_commit(cloned_database)

    async def scenario() -> None:
        async with business_session(cloned_database) as session:
            await session.execute(sa.text("DELETE FROM email_outbox"))

    with pytest.raises(sa.exc.ProgrammingError, match="permission denied"):
        asyncio.run(scenario())


def test_no_mail_server_on_the_last_attempt_ends_the_row_and_clears_its_content(
    cloned_database: ClonedDatabase,
) -> None:
    email_id = queue_and_commit(cloned_database)

    def no_sender() -> FakeSender:
        raise EmailNotConfiguredError("no host")

    async def scenario(*, last: bool) -> None:
        engine = engine_for(cloned_database)
        try:
            await deliver(
                create_session_factory(engine), no_sender, email_id, is_last_attempt=last, now=NOW
            )
        finally:
            await engine.dispose()

    with pytest.raises(EmailNotConfiguredError):
        asyncio.run(scenario(last=False))
    assert outbox_rows(cloned_database)[0][0] == "queued"
    with pytest.raises(EmailNotConfiguredError):
        asyncio.run(scenario(last=True))
    assert outbox_rows(cloned_database) == [
        ("failed", None, None, None, True, "person@example.org")
    ]
