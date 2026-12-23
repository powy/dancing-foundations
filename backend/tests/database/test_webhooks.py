"""Webhook events on a real database: stored once, queued with their row, applied once (ADR-0066).

Each test works on its own copy of the migrated database. The route runs under the application's
own start-up; the processing runs the task's function against the same database; what is read
back is read as the owner role.
"""

import asyncio
import base64
import datetime as dt
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager

import pytest
from database_access import business_session, engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.unit_of_work import unit_of_work
from app.core.webhook_signature import sign
from app.main import create_app
from app.platform.email.api import undeliverable_mark
from app.platform.tasks.api import TaskRun
from app.platform.webhooks.service import Duplicate, Stored, store_and_queue
from app.platform.webhooks.tasks import (
    ProcessWebhookEventArguments,
    process_event,
    run_process_event,
)

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

KEY = b"database-test-signing-key"
SECRET = "whsec_" + base64.b64encode(KEY).decode("ascii")
PATH = "/api/webhooks/resend"
EARLIER = dt.datetime(2026, 12, 20, 10, 0, tzinfo=dt.UTC)
LATER = dt.datetime(2026, 12, 21, 10, 0, tzinfo=dt.UTC)


@asynccontextmanager
async def committed(database: ClonedDatabase) -> AsyncIterator[AsyncSession]:
    """A unit of work on its own engine, which is closed with it."""
    engine = engine_for(database)
    try:
        async with unit_of_work(engine) as session:
            yield session
    finally:
        await engine.dispose()


def new_address() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        email_resend_webhook_secrets=SecretStr(SECRET),
    )
    with TestClient(create_app(settings)) as client:
        yield client


def create_account(database: ClonedDatabase, address: str) -> str:
    account_id = str(uuid.uuid4())  # noqa: TID251 - a test's own identifier
    owner_query(
        database,
        f"INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{address}', now())",
    )
    return account_id


def event(kind: str, address: str, at: dt.datetime, *, bounce: str | None = None) -> bytes:
    data: dict[str, object] = {"email_id": str(uuid.uuid4()), "to": [address]}  # noqa: TID251
    if bounce is not None:
        data["bounce"] = {"type": bounce, "subType": "General"}
    return json.dumps({"type": kind, "created_at": at.isoformat(), "data": data}).encode()


def deliver(client: TestClient, body: bytes, delivery_id: str | None = None) -> int:
    identifier = delivery_id or f"msg_{uuid.uuid4().hex}"  # noqa: TID251
    timestamp = str(int(utc_now().timestamp()))
    headers = {
        "svix-id": identifier,
        "svix-timestamp": timestamp,
        "svix-signature": sign(KEY, identifier, timestamp, body),
    }
    return int(client.post(PATH, content=body, headers=headers).status_code)


def count(database: ClonedDatabase, table: str) -> int:
    ((total,),) = owner_query(database, f"SELECT count(*) FROM {table}")  # noqa: S608
    return int(str(total))


def process_all(database: ClonedDatabase) -> list[bool]:
    ids = [row[0] for row in owner_query(database, "SELECT id FROM webhook_events ORDER BY id")]

    async def scenario() -> list[bool]:
        engine = engine_for(database)
        try:
            return [await process_event(engine, uuid.UUID(str(i))) for i in ids]
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def marks(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database, "SELECT address, reason, marked_at FROM email_deliverability ORDER BY address"
    )


@pytest.mark.req("CASE-HOOKS-004")
def test_an_event_is_stored_once_with_one_job_and_a_replay_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    body = event("email.bounced", new_address(), LATER, bounce="Permanent")

    assert deliver(api, body, "msg_one") == 200
    assert deliver(api, body, "msg_one") == 200

    assert count(cloned_database, "webhook_events") == 1
    assert count(cloned_database, "procrastinate_jobs") == 1
    ((provider, delivery_id, event_type, payload),) = owner_query(
        cloned_database, "SELECT provider, delivery_id, event_type, payload FROM webhook_events"
    )
    assert (provider, delivery_id, event_type) == ("resend", "msg_one", "email.bounced")
    assert payload == body.decode()
    ((event_id, task_name, arguments),) = owner_query(
        cloned_database,
        "SELECT event.id, job.task_name, job.args FROM webhook_events AS event, procrastinate_jobs AS job",
    )
    assert task_name == "platform.webhooks.process_event"
    assert arguments == {"event_id": str(event_id)}


@pytest.mark.req("CASE-HOOKS-004")
def test_the_task_body_applies_the_event_its_job_names(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    deliver(api, event("email.complained", address, LATER))
    monkeypatch.setenv("APP_DATABASE_URL", cloned_database.application_url)
    ((arguments,),) = owner_query(cloned_database, "SELECT args FROM procrastinate_jobs")

    asyncio.run(
        run_process_event(
            ProcessWebhookEventArguments.model_validate(arguments),
            TaskRun(attempt=1, is_last_attempt=False),
        )
    )

    assert marks(cloned_database) == [(address, "complained", LATER)]


def test_the_last_failed_attempt_is_reported_with_the_events_identifier_only(
    api: TestClient,
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    address = new_address()
    deliver(api, event("email.complained", address, LATER))
    # An event of a provider removed since: its processing can only fail.
    owner_query(cloned_database, "UPDATE webhook_events SET provider = 'removed'")
    ((event_id,),) = owner_query(cloned_database, "SELECT id FROM webhook_events")
    monkeypatch.setenv("APP_DATABASE_URL", cloned_database.application_url)
    arguments = ProcessWebhookEventArguments(event_id=uuid.UUID(str(event_id)))

    def errors_of(run: TaskRun) -> list[str]:
        caplog.clear()
        with pytest.raises(RuntimeError):
            asyncio.run(run_process_event(arguments, run))
        return [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]

    assert errors_of(TaskRun(attempt=1, is_last_attempt=False)) == []
    (message,) = errors_of(TaskRun(attempt=5, is_last_attempt=True))
    assert str(event_id) in message

    async def failing(*_: object) -> bool:
        raise RuntimeError(address)

    # Nothing of the error is copied: it may hold what the event held.
    monkeypatch.setattr("app.platform.webhooks.tasks.process_event", failing)
    (message,) = errors_of(TaskRun(attempt=5, is_last_attempt=True))
    assert address not in message

    async def aborted(*_: object) -> bool:
        raise asyncio.CancelledError

    # An abort by a worker that stops ends the job as well: it is reported the same way.
    monkeypatch.setattr("app.platform.webhooks.tasks.process_event", aborted)
    caplog.clear()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run_process_event(arguments, TaskRun(attempt=5, is_last_attempt=True)))
    assert [str(event_id) in r.getMessage() for r in caplog.records if r.levelname == "ERROR"] == [
        True
    ]


@pytest.mark.req("CASE-HOOKS-004")
def test_a_rolled_back_event_leaves_neither_its_row_nor_its_job(
    cloned_database: ClonedDatabase,
) -> None:
    async def scenario() -> tuple[object, object]:
        async with business_session(cloned_database) as session:
            stored = await store_and_queue(
                session, provider="resend", delivery_id="msg_a", event_type="x", payload="{}"
            )
            again = await store_and_queue(
                session, provider="resend", delivery_id="msg_a", event_type="x", payload="{}"
            )
            await session.rollback()
            return stored, again

    stored, again = asyncio.run(scenario())

    assert isinstance(stored, Stored)
    assert isinstance(again, Duplicate)
    assert count(cloned_database, "webhook_events") == 0
    assert count(cloned_database, "procrastinate_jobs") == 0


def test_the_same_identifier_from_another_provider_is_another_event(
    cloned_database: ClonedDatabase,
) -> None:
    async def scenario() -> list[object]:
        async with committed(cloned_database) as session:
            return [
                await store_and_queue(
                    session, provider=name, delivery_id="msg_a", event_type="x", payload="{}"
                )
                for name in ("resend", "other")
            ]

    outcomes = asyncio.run(scenario())

    assert all(isinstance(outcome, Stored) for outcome in outcomes)


@pytest.mark.req("CASE-HOOKS-008")
def test_a_hard_bounce_marks_the_address_once_however_often_the_event_is_processed(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    deliver(api, event("email.bounced", address, LATER, bounce="Permanent"))

    assert process_all(cloned_database) == [True]
    assert process_all(cloned_database) == [False]

    assert marks(cloned_database) == [(address, "bounced", LATER)]
    ((processed,),) = owner_query(cloned_database, "SELECT processed_at FROM webhook_events")
    assert processed is not None


@pytest.mark.req("CASE-HOOKS-008")
def test_a_complaint_and_a_suppression_mark_with_their_reason(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    complained, suppressed = new_address(), new_address()
    create_account(cloned_database, complained)
    create_account(cloned_database, suppressed)
    deliver(api, event("email.complained", complained, LATER))
    deliver(api, event("email.suppressed", suppressed, LATER))

    process_all(cloned_database)

    assert {(a, r) for a, r, _ in marks(cloned_database)} == {
        (complained, "complained"),
        (suppressed, "suppressed"),
    }


@pytest.mark.req("CASE-HOOKS-008")
def test_a_temporary_bounce_and_an_event_of_another_type_mark_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    assert deliver(api, event("email.bounced", address, LATER, bounce="Transient")) == 200
    assert deliver(api, event("email.delivered", address, LATER)) == 200

    # The delivery is answered and not stored; the temporary bounce is stored and does nothing.
    assert count(cloned_database, "webhook_events") == 1
    assert process_all(cloned_database) == [True]
    assert marks(cloned_database) == []


@pytest.mark.req("CASE-HOOKS-008")
def test_an_older_event_never_overwrites_a_newer_mark_and_a_newer_one_does(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    deliver(api, event("email.complained", address, LATER))
    deliver(api, event("email.bounced", address, EARLIER, bounce="Permanent"))

    process_all(cloned_database)

    assert marks(cloned_database) == [(address, "complained", LATER)]
    deliver(api, event("email.suppressed", address, LATER + dt.timedelta(days=1)))
    process_all(cloned_database)
    assert [r for _, r, _ in marks(cloned_database)] == ["suppressed"]


@pytest.mark.req("CASE-HOOKS-008")
def test_a_newer_mark_of_a_former_address_never_blocks_the_mark_of_the_current_one(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    former, current = new_address(), new_address()
    account_id = create_account(cloned_database, former)
    deliver(api, event("email.complained", former, LATER))
    process_all(cloned_database)
    owner_query(
        cloned_database,
        f"UPDATE accounts SET email = '{current}' WHERE id = '{account_id}'",  # noqa: S608
    )

    deliver(api, event("email.bounced", current, EARLIER, bounce="Permanent"))
    process_all(cloned_database)

    assert marks(cloned_database) == [(current, "bounced", EARLIER)]


@pytest.mark.req("CASE-HOOKS-008")
def test_an_event_for_an_address_no_account_uses_marks_nothing_and_is_still_processed(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    deliver(api, event("email.bounced", new_address(), LATER, bounce="Permanent"))

    assert process_all(cloned_database) == [True]
    assert marks(cloned_database) == []


@pytest.mark.req("CASE-HOOKS-008")
def test_a_mark_counts_only_while_the_account_keeps_the_address_it_names(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    deliver(api, event("email.bounced", address, LATER, bounce="Permanent"))
    process_all(cloned_database)

    async def read() -> object:
        async with business_session(cloned_database) as session:
            return await undeliverable_mark(session, uuid.UUID(account_id))

    mark = asyncio.run(read())
    assert mark is not None
    assert (mark.address, mark.reason) == (address, "bounced")  # type: ignore[attr-defined]
    owner_query(
        cloned_database,
        f"UPDATE accounts SET email = '{new_address()}' WHERE id = '{account_id}'",  # noqa: S608
    )
    assert asyncio.run(read()) is None


@pytest.mark.req("CASE-HOOKS-008")
def test_an_account_being_deleted_is_not_marked(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    owner_query(
        cloned_database,
        f"UPDATE accounts SET status = 'being_deleted' WHERE id = '{account_id}'",  # noqa: S608
    )
    deliver(api, event("email.complained", address, LATER))

    assert process_all(cloned_database) == [True]
    assert marks(cloned_database) == []


def test_the_signature_is_checked_on_the_bytes_received_and_those_are_stored(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    # Compact separators but one space, and a `é` escape: `json.dumps(json.loads(body))` writes other bytes.
    body = (
        b'{"type": "email.bounced","created_at":"2026-12-21T10:00:00+00:00",'
        b'"data":{"to":["caf\\u00e9@example.org"],"bounce":{"type":"Permanent"}}}'
    )
    assert json.dumps(json.loads(body)).encode() != body

    assert deliver(api, body) == 200
    assert owner_query(cloned_database, "SELECT payload FROM webhook_events") == [(body.decode(),)]


def test_a_signed_body_in_another_encoding_is_answered_and_not_stored(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    body = event("email.bounced", new_address(), LATER, bounce="Permanent").decode()

    assert deliver(api, body.encode("utf-16")) == 200
    assert count(cloned_database, "webhook_events") == 0


def test_a_signed_event_that_is_not_the_providers_shape_is_stored_and_ignored(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    body = json.dumps({"type": "email.bounced", "data": "not an object"}).encode()

    assert deliver(api, body) == 200

    assert process_all(cloned_database) == [True]
    assert marks(cloned_database) == []


def test_a_bad_signature_stores_nothing(api: TestClient, cloned_database: ClonedDatabase) -> None:
    body = event("email.bounced", new_address(), LATER, bounce="Permanent")
    timestamp = str(int(utc_now().timestamp()))

    response = api.post(
        PATH,
        content=body,
        headers={"svix-id": "msg_x", "svix-timestamp": timestamp, "svix-signature": "v1,AAAA"},
    )

    assert response.status_code == 401
    assert count(cloned_database, "webhook_events") == 0
    assert count(cloned_database, "procrastinate_jobs") == 0
