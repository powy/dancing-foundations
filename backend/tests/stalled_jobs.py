"""Helpers of the tests that sweep the jobs a dead worker left running."""

import asyncio
import json

import pytest
from database_access import owner_query
from database_server import ClonedDatabase

from app.platform.tasks.api import open_job_manager
from app.platform.tasks.operations import StalledOutcome, retry_stalled

SECONDS_SINCE_HEARTBEAT = 30


def stalled_job(
    database: ClonedDatabase,
    task_name: str,
    arguments: dict[str, str],
    *,
    earlier_attempts: int,
    queueing_lock: str | None = None,
) -> int:
    """Write a running job whose worker died, after `earlier_attempts` attempts that ended.

    The values are the test's own constants.
    """
    owner_query(
        database,
        "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() - interval '1 hour')",
    )
    lock = "NULL" if queueing_lock is None else f"'{queueing_lock}'"
    ((job_id,),) = owner_query(
        database,
        "INSERT INTO procrastinate_jobs (queue_name, task_name, args, status, attempts,"  # noqa: S608
        f" queueing_lock, worker_id) VALUES ('default', '{task_name}', '{json.dumps(arguments)}',"
        f" 'doing', {earlier_attempts}, {lock}, (SELECT max(id) FROM procrastinate_workers))"
        " RETURNING id",
    )
    return int(str(job_id))


def sweep(database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch) -> StalledOutcome:
    """Run the sweep once, with the settings a worker on `database` would have."""
    monkeypatch.setenv("APP_ENVIRONMENT", "test")
    monkeypatch.setenv("APP_DATABASE_URL", database.application_url)

    async def run() -> StalledOutcome:
        async with open_job_manager(database.application_url) as manager:
            return await retry_stalled(manager, seconds_since_heartbeat=SECONDS_SINCE_HEARTBEAT)

    return asyncio.run(run())


def job_state(database: ClonedDatabase, job_id: int) -> tuple[str, int]:
    """The engine's status of the job and the attempts it counts as ended."""
    ((status, attempts),) = owner_query(
        database,
        f"SELECT status::text, attempts FROM procrastinate_jobs WHERE id = {job_id}",  # noqa: S608
    )
    return str(status), int(str(attempts))
