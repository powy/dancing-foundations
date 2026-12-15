"""The queue behind the task interface: Procrastinate, writing on the session's connection.

Only `api.py` uses this module. The application's own connector never opens a pool: a job is
written with the driver connection of the caller's session, so it is part of the business
transaction (ADR-0053). The worker, which needs a pool, is not built yet.
"""

from typing import Any, cast

from procrastinate import App, PsycopgConnector
from procrastinate.exceptions import AlreadyEnqueued
from psycopg import AsyncConnection
from psycopg.pq import TransactionStatus
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# No pool is configured and none is opened: enqueueing uses the connection it is given.
app = App(connector=PsycopgConnector())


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
