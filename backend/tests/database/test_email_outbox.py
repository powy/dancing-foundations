"""The email outbox on a real database: written with the business change, ended once (ADR-0041)."""

import asyncio
import datetime as dt
import uuid
from dataclasses import dataclass, field

import pytest
import sqlalchemy as sa
from database_access import business_session, engine_for, owner_query
from database_server import ClonedDatabase
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from stalled_jobs import job_state, stalled_job, sweep

from app.core.database import create_session_factory
from app.core.email_transport import (
    Delivered,
    Email,
    EmailNotConfiguredError,
    EmailSender,
    EmailSendError,
    Refused,
)
from app.platform.email import tasks as email_tasks
from app.platform.email.api import EmailToSend, queue_email
from app.platform.email.tasks import SEND_EMAIL, deliver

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
    database: ClonedDatabase, sender: EmailSender, email_id: uuid.UUID, *, last: bool = False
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


class AbortedSender:
    """Stopped by the worker while the mail server has not answered (ADR-0080)."""

    async def send(self, email: Email) -> Delivered | Refused:
        raise asyncio.CancelledError


def test_an_aborted_last_attempt_ends_the_row_and_clears_its_content(
    cloned_database: ClonedDatabase,
) -> None:
    email_id = queue_and_commit(cloned_database)

    # An earlier attempt is retried by the queue (ADR-0211): the email waits for it.
    with pytest.raises(asyncio.CancelledError):
        run_delivery(cloned_database, AbortedSender(), email_id)
    (queued,) = outbox_rows(cloned_database)
    assert queued[:2] == ("queued", "Your link")

    with pytest.raises(asyncio.CancelledError):
        run_delivery(cloned_database, AbortedSender(), email_id, last=True)
    assert outbox_rows(cloned_database) == [
        ("failed", None, None, None, True, "person@example.org")
    ]


def test_a_last_attempt_aborted_before_the_email_is_read_ends_the_row_too(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    email_id = queue_and_commit(cloned_database)

    async def aborted_read(*_: object) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(email_tasks, "read_pending", aborted_read)

    with pytest.raises(asyncio.CancelledError):
        run_delivery(cloned_database, FakeSender(), email_id)
    (queued,) = outbox_rows(cloned_database)
    assert queued[:2] == ("queued", "Your link")

    with pytest.raises(asyncio.CancelledError):
        run_delivery(cloned_database, FakeSender(), email_id, last=True)
    assert outbox_rows(cloned_database) == [
        ("failed", None, None, None, True, "person@example.org")
    ]


@pytest.mark.parametrize("last", [True, False])
def test_an_attempt_aborted_while_the_acceptance_is_recorded_ends_the_row_as_sent(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch, *, last: bool
) -> None:
    # On an earlier attempt too: a retry would send again an email known to be accepted.
    email_id = queue_and_commit(cloned_database)
    finish = email_tasks.finish

    async def scenario() -> None:
        recording = asyncio.Event()

        async def slow_finish(
            session_factory: async_sessionmaker[AsyncSession],
            identifier: uuid.UUID,
            status: str,
            now: dt.datetime,
        ) -> None:
            recording.set()
            await asyncio.sleep(0.1)
            await finish(session_factory, identifier, status, now)

        monkeypatch.setattr(email_tasks, "finish", slow_finish)
        engine = engine_for(cloned_database)
        try:
            delivery = asyncio.create_task(
                deliver(
                    create_session_factory(engine),
                    FakeSender,
                    email_id,
                    is_last_attempt=last,
                    now=NOW,
                )
            )
            await recording.wait()
            delivery.cancel()
            with pytest.raises(asyncio.CancelledError):
                await delivery
        finally:
            await engine.dispose()

    asyncio.run(scenario())

    assert outbox_rows(cloned_database) == [("sent", None, None, None, True, "person@example.org")]


@pytest.mark.req("CASE-JOBS-005")
def test_a_stalled_email_is_retried_until_its_fifth_attempt_which_ends_the_row(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    email_id = queue_and_commit(cloned_database)
    owner_query(cloned_database, "DELETE FROM procrastinate_jobs")
    arguments = {"email_id": str(email_id)}

    fourth = stalled_job(cloned_database, SEND_EMAIL.name, arguments, earlier_attempts=3)
    assert sweep(cloned_database, monkeypatch).retried == (fourth,)
    (queued,) = outbox_rows(cloned_database)
    assert queued[:2] == ("queued", "Your link")

    fifth = stalled_job(cloned_database, SEND_EMAIL.name, arguments, earlier_attempts=4)
    assert sweep(cloned_database, monkeypatch).failed == (fifth,)
    assert job_state(cloned_database, fifth) == ("failed", 5)
    assert outbox_rows(cloned_database) == [
        ("failed", None, None, None, True, "person@example.org")
    ]


def test_a_stalled_email_that_was_already_sent_stays_sent(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The worker died between the end of the row and the end of the job.
    email_id = queue_and_commit(cloned_database)
    run_delivery(cloned_database, FakeSender(), email_id)
    owner_query(cloned_database, "DELETE FROM procrastinate_jobs")
    job_id = stalled_job(
        cloned_database, SEND_EMAIL.name, {"email_id": str(email_id)}, earlier_attempts=4
    )

    assert sweep(cloned_database, monkeypatch).failed == (job_id,)

    assert outbox_rows(cloned_database) == [("sent", None, None, None, True, "person@example.org")]
