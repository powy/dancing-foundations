"""An email through the outbox, a real worker and Mailpit (ADR-0020, ADR-0041).

The proof of the outbox: an email written in a transaction that rolls back is never sent, and a
committed one arrives in Mailpit once. The worker is a real process, the mail server is the
Mailpit of `mise run services:test`, and each test reads only its own recipient's messages, so
tests running side by side never see each other's (ADR-0020).
"""

import asyncio
import uuid
from pathlib import Path

import httpx
import pytest
from database_access import business_session, owner_query
from database_server import ClonedDatabase, TestServer
from worker_processes import start_worker, stop_worker, wait_until

from app.platform.email.api import EmailToSend, queue_email

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

SETTLE_SECONDS = 3.0


def worker_environment(server: TestServer) -> dict[str, str]:
    return {
        "APP_EMAIL_SMTP_HOST": "127.0.0.1",
        "APP_EMAIL_SMTP_PORT": str(server.mailpit_smtp_port),
        "APP_EMAIL_FROM_ADDRESS": "noreply@dancing.test",
    }


def messages_to(server: TestServer, recipient: str) -> list[dict[str, object]]:
    response = httpx.get(
        f"http://127.0.0.1:{server.mailpit_http_port}/api/v1/search",
        params={"query": f"to:{recipient}"},
        timeout=5,
    )
    response.raise_for_status()
    found: list[dict[str, object]] = response.json()["messages"]
    return found


def new_recipient() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


def email_to(recipient: str) -> EmailToSend:
    return EmailToSend(
        recipient=recipient,
        subject="Confirm your address",
        text="Open https://example.org/confirm#token=abc",
        html='<p><a href="https://example.org/confirm#token=abc">Confirm</a></p>',
    )


def statuses(database: ClonedDatabase) -> list[str]:
    return [str(row[0]) for row in owner_query(database, "SELECT status FROM email_outbox")]


def test_a_rolled_back_email_is_never_sent_and_a_committed_one_arrives_once(
    cloned_database: ClonedDatabase, test_server: TestServer, tmp_path: Path
) -> None:
    rolled_back, committed = new_recipient(), new_recipient()

    async def scenario() -> None:
        async with business_session(cloned_database) as session:
            await queue_email(session, email_to(rolled_back))
            await session.rollback()
        async with business_session(cloned_database) as session:
            await queue_email(session, email_to(committed))
            await session.commit()

    asyncio.run(scenario())
    log = tmp_path / "worker.log"
    worker = start_worker(cloned_database, tmp_path, log, worker_environment(test_server))
    try:
        wait_until(lambda: statuses(cloned_database) == ["sent"], "the email was sent", log)
        wait_until(lambda: len(messages_to(test_server, committed)) == 1, "Mailpit got it", log)
        # Give the worker time to send a second copy or the rolled-back one, if it were going to.
        asyncio.run(asyncio.sleep(SETTLE_SECONDS))
    finally:
        stop_worker(worker)

    (message,) = messages_to(test_server, committed)
    assert message["Subject"] == "Confirm your address"
    assert messages_to(test_server, rolled_back) == []
    assert owner_query(
        cloned_database, "SELECT status, subject, text_body, html_body FROM email_outbox"
    ) == [("sent", None, None, None)]


def test_a_mail_server_that_is_down_keeps_the_email_queued_for_the_retry(
    cloned_database: ClonedDatabase, test_server: TestServer, tmp_path: Path
) -> None:
    recipient = new_recipient()

    async def scenario() -> None:
        async with business_session(cloned_database) as session:
            await queue_email(session, email_to(recipient))
            await session.commit()

    asyncio.run(scenario())
    log = tmp_path / "worker.log"
    # A port nobody listens on: the connection is refused, as when the server is down.
    environment = {**worker_environment(test_server), "APP_EMAIL_SMTP_PORT": "1"}
    worker = start_worker(cloned_database, tmp_path, log, environment)
    try:
        wait_until(
            lambda: (
                owner_query(
                    cloned_database,
                    "SELECT attempts FROM procrastinate_jobs WHERE task_name = 'platform.email.send'",
                )
                == [(1,)]
            ),
            "the first attempt failed and the job waits for its retry",
            log,
        )
    finally:
        stop_worker(worker)

    assert statuses(cloned_database) == ["queued"]
    assert messages_to(test_server, recipient) == []
