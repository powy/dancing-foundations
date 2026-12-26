"""The queue behind the task interface: Procrastinate, writing on the session's connection.

Only `api.py` uses this module. The application's own connector never opens a pool: a job is
written with the driver connection of the caller's session, so it is part of the business
transaction (ADR-0053). The worker is the one place that opens a pool: `run_worker`.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, cast

from procrastinate import App, JobContext, PsycopgConnector, RetryStrategy
from procrastinate.exceptions import AlreadyEnqueued
from procrastinate.manager import JobManager
from psycopg import AsyncConnection
from psycopg.pq import TransactionStatus
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import UTC_CONNECTION_OPTIONS

# No pool is configured and none is opened: enqueueing uses the connection it is given.
app = App(connector=PsycopgConnector())


@dataclass(frozen=True)
class RegisteredTask:
    """What the upkeep and the operator need of a task beyond the engine's own record of it."""

    retries: int
    # Called with the job's raw arguments; None when the task leaves nothing to end.
    give_up: Callable[[dict[str, Any]], Awaitable[None]] | None
    # Why an operator may not retry a failed job of the task; None when they may.
    no_retry_reason: str | None


_registered_tasks: dict[str, RegisteredTask] = {}


def registered_task(name: str) -> RegisteredTask | None:
    """The task `register_handler` recorded, or None for one this process does not know."""
    return _registered_tasks.get(name)


async def insert_job(
    session: AsyncSession,
    *,
    task_name: str,
    arguments: dict[str, Any],
    lock: str | None,
    queueing_lock: str | None,
) -> int | None:
    """Insert the job on `session`'s connection; return its id, or None if the key is taken.

    The insert runs in a savepoint: a refusal for a pending queueing key rolls back to it, so
    the business transaction stays usable. Nothing else is caught.
    """
    driver_connection = await _driver_connection(session)
    if driver_connection.info.transaction_status == TransactionStatus.IDLE:
        # SQLAlchemy begins lazily, with the first statement. Without an open transaction,
        # psycopg's `transaction()` would begin its own and commit the job by itself.
        await session.execute(text("SELECT 1"))
    if driver_connection.info.transaction_status != TransactionStatus.INTRANS:
        raise RuntimeError("the session has no open transaction: a job needs the caller's")
    deferrer = app.configure_task(
        task_name,
        lock=lock,
        queueing_lock=queueing_lock,
        connection=driver_connection,
    )
    try:
        # The savepoint is psycopg's own: SQLAlchemy's did not clear the failed state here.
        async with driver_connection.transaction():
            return await deferrer.defer_async(**arguments)
    except AlreadyEnqueued:
        return None


async def _driver_connection(session: AsyncSession) -> AsyncConnection:
    """Return the psycopg connection under the session's current transaction."""
    sqlalchemy_connection = await session.connection()
    raw = await sqlalchemy_connection.get_raw_connection()
    # `driver_connection` is the psycopg connection itself, not SQLAlchemy's adapter around it.
    return cast(AsyncConnection, raw.driver_connection)


def _worker_conninfo(database_url: str) -> str:
    """Return the libpq connection string for the SQLAlchemy URL of the application role."""
    return make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)


async def run_worker(database_url: str, *, shutdown_graceful_timeout: float) -> None:
    """Run a worker on the registered tasks until it receives a stop signal (ADR-0080, point 7).

    On `SIGINT` or `SIGTERM` the worker stops fetching jobs and lets the running ones finish
    for `shutdown_graceful_timeout` seconds; after it, it asks them to abort. The pool opens
    here and closes before this returns, whatever the way out.
    """
    connector = PsycopgConnector(
        conninfo=_worker_conninfo(database_url), kwargs={"options": UTC_CONNECTION_OPTIONS}
    )
    # `replace_connector` swaps the connector of the app itself, so a task that defers another
    # one, or a periodic task, finds the open pool; the deprecated `with_connector` copies the
    # app and leaves each task pointing at the one with no pool.
    with app.replace_connector(connector) as worker_app:
        async with worker_app.open_async():
            await worker_app.run_worker_async(shutdown_graceful_timeout=shutdown_graceful_timeout)


@asynccontextmanager
async def open_job_manager(database_url: str) -> AsyncIterator[JobManager]:
    """The engine's job manager on its own pool, for the operations commands; closed on exit.

    Retrying or canceling a job goes through the engine's own functions, never its tables
    (ADR-0074, point 4). The pool is small: a command does one thing and ends.
    """
    connector = PsycopgConnector(
        conninfo=_worker_conninfo(database_url),
        kwargs={"options": UTC_CONNECTION_OPTIONS},
        min_size=1,
        max_size=2,
    )
    with app.replace_connector(connector) as operations_app:
        async with operations_app.open_async():
            yield operations_app.job_manager


def register_handler(  # noqa: PLR0913 - the task's own declaration
    name: str,
    handler: Callable[[dict[str, Any], int, bool], Awaitable[None]],
    *,
    retries: int,
    backoff_base_seconds: int,
    periodic_cron: str | None = None,
    give_up: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    no_retry_reason: str | None = None,
) -> None:
    """Register `handler` as the task `name`, retried `retries` times with an exponential wait.

    With `periodic_cron` the worker also defers it on that schedule, with the tick's time as the
    `timestamp` argument and a queueing lock named after the task, so no second job waits behind a pending one (a run still
    in progress is not stopped from overlapping with the next: every task is idempotent).

    The handler gets the raw arguments, the attempt's number (from 1) and whether it is the last
    one: a failure of the last attempt is final. The wait before retry n is
    `backoff_base_seconds ** n` seconds. The retries and `give_up` are recorded for the sweep of
    stalled jobs, which ends the job of a worker that died on the last attempt, and
    `no_retry_reason` for the operator who asks to retry a failed job.
    """
    _registered_tasks[name] = RegisteredTask(retries, give_up, no_retry_reason)
    strategy = (
        RetryStrategy(max_attempts=retries, exponential_wait=backoff_base_seconds)
        if retries > 0
        else False
    )

    declare = app.task(
        name=name,
        pass_context=True,
        retry=strategy,
        queueing_lock=name if periodic_cron is not None else None,
    )

    @declare
    async def run(context: JobContext, /, **arguments: Any) -> None:  # noqa: ANN401 - the model parses them
        # `attempts` counts the earlier attempts: 0 on the first run.
        done = context.job.attempts
        await handler(arguments, done + 1, done >= retries)

    if periodic_cron is not None:
        # The library types a periodic task's `timestamp` as an integer; ours arrives in `arguments`.
        app.periodic(cron=periodic_cron)(cast(Any, run))
