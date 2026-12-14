"""The task interface against the real queue, on a database built by Alembic alone (ADR-0053).

The first acceptance test of background work: a job is part of the business transaction. It
rolls back with it, appears with it, and is invisible to every other connection before the
commit. It ends with a real worker running the job, which proves the queue's schema too.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import sqlalchemy as sa
from database_server import ClonedDatabase
from procrastinate import App, PsycopgConnector
from procrastinate.exceptions import ConnectorException
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Environment, Settings
from app.core.database import create_database_engine, create_session_factory
from app.platform.tasks.api import AlreadyQueued, Enqueued, TaskDefinition, enqueue

pytestmark = [pytest.mark.database, pytest.mark.real_commit]


class SendWelcomeArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: str


SEND_WELCOME = TaskDefinition(name="tests.send_welcome", arguments=SendWelcomeArguments)


def engine_for(database: ClonedDatabase) -> AsyncEngine:
    settings = Settings(
        environment=Environment.TEST, database_url=SecretStr(database.application_url)
    )
    return create_database_engine(settings)


def owner_query(database: ClonedDatabase, statement: str) -> list[tuple[object, ...]]:
    engine = sa.create_engine(database.owner_url)
    try:
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement))
            return [tuple(row) for row in result] if result.returns_rows else []
    finally:
        engine.dispose()


@asynccontextmanager
async def business_session(database: ClonedDatabase) -> AsyncIterator[AsyncSession]:
    """A session as the application role, on a table that stands for the business data."""
    engine = engine_for(database)
    try:
        async with create_session_factory(engine)() as session:
            yield session
    finally:
        await engine.dispose()


@pytest.fixture
def business_table(cloned_database: ClonedDatabase) -> ClonedDatabase:
    owner_query(cloned_database, "CREATE TABLE business_probe (label text PRIMARY KEY)")
    owner_query(
        cloned_database,
        "GRANT SELECT, INSERT ON business_probe TO " + _application_role(cloned_database),
    )
    return cloned_database


def _application_role(database: ClonedDatabase) -> str:
    return str(sa.make_url(database.application_url).username)


def count(database: ClonedDatabase, table: str) -> int:
    ((total,),) = owner_query(database, f"SELECT count(*) FROM {table}")  # noqa: S608
    return int(str(total))


async def write_business_row_and_job(session: AsyncSession) -> Enqueued | AlreadyQueued:
    await session.execute(sa.text("INSERT INTO business_probe VALUES ('created')"))
    return await enqueue(session, SEND_WELCOME, SendWelcomeArguments(account_id="a-1"))


def test_rolling_back_leaves_no_job_and_no_business_row(business_table: ClonedDatabase) -> None:
    async def scenario() -> None:
        async with business_session(business_table) as session:
            outcome = await write_business_row_and_job(session)
            assert isinstance(outcome, Enqueued)
            await session.rollback()

    asyncio.run(scenario())

    assert count(business_table, "procrastinate_jobs") == 0
    assert count(business_table, "business_probe") == 0


def test_committing_leaves_exactly_one_job_with_its_business_row(
    business_table: ClonedDatabase,
) -> None:
    async def scenario() -> Enqueued:
        async with business_session(business_table) as session:
            outcome = await write_business_row_and_job(session)
            assert isinstance(outcome, Enqueued)
            await session.commit()
            return outcome

    outcome = asyncio.run(scenario())

    assert count(business_table, "business_probe") == 1
    assert owner_query(
        business_table, "SELECT id, task_name, status::text, args::text FROM procrastinate_jobs"
    ) == [(outcome.job_id, "tests.send_welcome", "todo", '{"account_id": "a-1"}')]


def test_another_connection_sees_neither_the_row_nor_the_job_before_the_commit(
    business_table: ClonedDatabase,
) -> None:
    async def scenario() -> tuple[int, int, int, int]:
        async with business_session(business_table) as session:
            await write_business_row_and_job(session)
            before = (
                count(business_table, "business_probe"),
                count(business_table, "procrastinate_jobs"),
            )
            await session.commit()
            after = (
                count(business_table, "business_probe"),
                count(business_table, "procrastinate_jobs"),
            )
            return (*before, *after)

    assert asyncio.run(scenario()) == (0, 0, 1, 1)


def test_a_job_with_a_pending_queueing_key_is_refused_and_the_transaction_stays_usable(
    business_table: ClonedDatabase,
) -> None:
    async def scenario() -> tuple[Enqueued | AlreadyQueued, Enqueued | AlreadyQueued]:
        async with business_session(business_table) as session:
            arguments = SendWelcomeArguments(account_id="a-1")
            first = await enqueue(session, SEND_WELCOME, arguments, queueing_lock="welcome:a-1")
            second = await enqueue(session, SEND_WELCOME, arguments, queueing_lock="welcome:a-1")
            await session.execute(sa.text("INSERT INTO business_probe VALUES ('after')"))
            await session.commit()
            return first, second

    first, second = asyncio.run(scenario())

    assert isinstance(first, Enqueued)
    assert second == AlreadyQueued("welcome:a-1")
    assert count(business_table, "procrastinate_jobs") == 1
    assert count(business_table, "business_probe") == 1


def test_a_failed_enqueue_fails_the_whole_operation(business_table: ClonedDatabase) -> None:
    # The queue refuses the insert, as a database that is out of reach or full would.
    owner_query(
        business_table,
        "REVOKE INSERT ON procrastinate_jobs FROM " + _application_role(business_table),
    )

    async def scenario() -> None:
        async with business_session(business_table) as session:
            await write_business_row_and_job(session)
            await session.commit()

    with pytest.raises(ConnectorException):
        asyncio.run(scenario())

    assert count(business_table, "procrastinate_jobs") == 0
    assert count(business_table, "business_probe") == 0


def test_a_real_worker_runs_the_job_that_was_committed(business_table: ClonedDatabase) -> None:
    received: list[str] = []
    worker_app = App(
        connector=PsycopgConnector(
            conninfo=sa.make_url(business_table.application_url)
            .set(drivername="postgresql")
            .render_as_string(hide_password=False)
        )
    )

    @worker_app.task(name=SEND_WELCOME.name)
    def send_welcome(account_id: str) -> None:
        received.append(account_id)

    async def scenario() -> None:
        async with business_session(business_table) as session:
            await write_business_row_and_job(session)
            await session.commit()
        async with worker_app.open_async():
            await worker_app.run_worker_async(wait=False, install_signal_handlers=False)

    asyncio.run(scenario())

    assert received == ["a-1"]
    assert owner_query(business_table, "SELECT status::text FROM procrastinate_jobs") == [
        ("succeeded",)
    ]


def test_a_job_enqueued_before_any_other_statement_still_rolls_back(
    business_table: ClonedDatabase,
) -> None:
    async def scenario() -> tuple[int, int]:
        async with business_session(business_table) as session:
            await enqueue(session, SEND_WELCOME, SendWelcomeArguments(account_id="a-1"))
            before_commit = count(business_table, "procrastinate_jobs")
            await session.execute(sa.text("INSERT INTO business_probe VALUES ('created')"))
            await session.rollback()
            return before_commit, count(business_table, "procrastinate_jobs")

    assert asyncio.run(scenario()) == (0, 0)


def test_a_refusal_keeps_the_work_done_before_it(business_table: ClonedDatabase) -> None:
    async def scenario() -> None:
        async with business_session(business_table) as session:
            arguments = SendWelcomeArguments(account_id="a-1")
            await enqueue(session, SEND_WELCOME, arguments, queueing_lock="k")
            await session.commit()
        async with business_session(business_table) as session:
            await session.execute(sa.text("INSERT INTO business_probe VALUES ('before')"))
            refused = await enqueue(session, SEND_WELCOME, arguments, queueing_lock="k")
            assert refused == AlreadyQueued("k")
            await session.commit()

    asyncio.run(scenario())

    assert count(business_table, "business_probe") == 1
    assert count(business_table, "procrastinate_jobs") == 1


def test_the_queueing_key_is_scoped_to_its_task(business_table: ClonedDatabase) -> None:
    other = TaskDefinition(name="tests.other", arguments=SendWelcomeArguments)

    async def scenario() -> tuple[Enqueued | AlreadyQueued, Enqueued | AlreadyQueued]:
        async with business_session(business_table) as session:
            arguments = SendWelcomeArguments(account_id="a-1")
            first = await enqueue(session, SEND_WELCOME, arguments, queueing_lock="a-1")
            second = await enqueue(session, other, arguments, queueing_lock="a-1")
            await session.commit()
            return first, second

    first, second = asyncio.run(scenario())

    assert isinstance(first, Enqueued)
    assert isinstance(second, Enqueued)


def test_a_task_name_or_model_the_queue_cannot_hold_is_refused() -> None:
    class Mutable(BaseModel):
        account_id: str

    with pytest.raises(ValueError, match="valid task name"):
        TaskDefinition(name="Bad Name", arguments=SendWelcomeArguments)
    with pytest.raises(ValueError, match="valid task name"):
        TaskDefinition(name="a" * 129, arguments=SendWelcomeArguments)
    with pytest.raises(ValueError, match="immutable"):
        TaskDefinition(name="tests.mutable", arguments=Mutable)
