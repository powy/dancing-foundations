"""The queue's upkeep on a real worker and a real database (ADR-0079, ADR-0080 point 7).

A killed worker's job is retried; finished jobs are removed after their delay and nothing
else is; and a job that waits on an external call holds no transaction while it waits.
"""

import asyncio
import signal
import time
from pathlib import Path

import pytest
import sqlalchemy as sa
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from pydantic import BaseModel, ConfigDict
from worker_processes import (
    EXIT_TIMEOUT_SECONDS,
    LabelArguments,
    enqueue_with,
    job_statuses,
    start_worker,
    stop_worker,
    wait_until,
)

from app.core.retention import RETENTION_REGISTRY, undeclared_tables, unknown_entries
from app.platform.tasks.api import AlreadyQueued, Enqueued, TaskDefinition, enqueue
from app.platform.tasks.operations import RETRY_STALLED_JOBS

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

# The delay of `tests.retry_stalled_now` in `worker_entry.py`: the registered task waits 30 s.
STALLED_AFTER_TEST_SECONDS = 5.0
OLD_DAYS = 31


class UpkeepArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    timestamp: int


HANG_FIRST_TIME = TaskDefinition(name="tests.hang_first_time", arguments=LabelArguments)
EXTERNAL_CALL = TaskDefinition(name="tests.external_call", arguments=LabelArguments)
# The registered tasks, to be enqueued by hand as an operator would.
RETRY_STALLED = TaskDefinition(name=RETRY_STALLED_JOBS, arguments=UpkeepArguments)
# The same work through the functions the tasks call, with the delay of a test (`worker_entry`).
RETRY_STALLED_NOW = TaskDefinition(name="tests.retry_stalled_now", arguments=LabelArguments)
REMOVE_FINISHED_NOW = TaskDefinition(name="tests.remove_finished_now", arguments=LabelArguments)


@pytest.mark.req("CASE-JOBS-003")
def test_a_job_of_a_killed_worker_is_retried_and_finishes(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    first_log, second_log = tmp_path / "first.log", tmp_path / "second.log"
    first = start_worker(cloned_database, tmp_path, first_log)
    second = None
    try:
        enqueue_with(cloned_database, HANG_FIRST_TIME, LabelArguments(label="lost"))
        wait_until(lambda: (tmp_path / "lost.started").exists(), "the job starting", first_log)
        first.send_signal(signal.SIGKILL)  # no shutdown, no heartbeat, the job stays `doing`
        first.wait(EXIT_TIMEOUT_SECONDS)
        assert job_statuses(cloned_database) == {"lost": "doing"}

        second = start_worker(cloned_database, tmp_path, second_log)
        # Nothing else would send the job back: the library does not retry it on its own.
        time.sleep(STALLED_AFTER_TEST_SECONDS + 1)
        enqueue_with(cloned_database, RETRY_STALLED_NOW, LabelArguments(label="sweep"))
        wait_until(
            lambda: job_statuses(cloned_database).get("lost") == "succeeded",
            "the retried job finishing",
            second_log,
        )
    finally:
        stop_worker(first)
        if second is not None:
            stop_worker(second)

    ((attempts,),) = owner_query(
        cloned_database, "SELECT attempts FROM procrastinate_jobs WHERE args->>'label' = 'lost'"
    )
    assert attempts == 2


def test_a_starting_worker_runs_the_registered_retry_of_stalled_jobs(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    log = tmp_path / "process.log"
    worker = start_worker(cloned_database, tmp_path, log)

    def retry_task_succeeded() -> bool:
        rows = owner_query(
            cloned_database,
            "SELECT status::text FROM procrastinate_jobs"  # noqa: S608 - a constant of the code
            f" WHERE task_name = '{RETRY_STALLED_JOBS}'",
        )
        return "succeeded" in [str(status) for (status,) in rows]

    try:
        # The worker defers the tick it finds due when it starts, then runs it.
        wait_until(retry_task_succeeded, "the periodic retry", log)
    finally:
        stop_worker(worker)


def test_a_second_manual_retry_is_refused_while_one_is_pending(
    cloned_database: ClonedDatabase,
) -> None:
    async def twice() -> tuple[object, object]:
        async with business_session(cloned_database) as session:
            first = await enqueue(session, RETRY_STALLED, UpkeepArguments(timestamp=1))
            second = await enqueue(session, RETRY_STALLED, UpkeepArguments(timestamp=2))
            await session.commit()
            return first, second

    first, second = asyncio.run(twice())

    assert isinstance(first, Enqueued)
    assert second == AlreadyQueued(RETRY_STALLED_JOBS)


def test_a_job_stalled_again_after_its_attempts_ends_failed_and_the_others_go_on(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    # Three stalled jobs of a worker with no heartbeat: one started 3 times, one once, and
    # one whose queueing key a newer waiting job holds (it cannot be put back).
    owner_query(
        cloned_database,
        "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() - interval '1 hour')",
    )
    for label, attempts in (("many", 3), ("once", 1), ("held", 1)):
        owner_query(
            cloned_database,
            "INSERT INTO procrastinate_jobs (queue_name, task_name, args, status, attempts,"  # noqa: S608
            f" queueing_lock, worker_id) VALUES ('default', 'tests.busy',"
            f" '{{\"label\": \"{label}\"}}', 'doing', {attempts}, NULL,"
            " (SELECT max(id) FROM procrastinate_workers))",
        )
    owner_query(
        cloned_database,
        "INSERT INTO procrastinate_jobs (queue_name, task_name, args, status, queueing_lock,"
        " scheduled_at) VALUES ('default', 'tests.busy', '{\"label\": \"newer\"}', 'todo',"
        " 'k', now() + interval '1 day')",
    )
    owner_query(
        cloned_database,
        "UPDATE procrastinate_jobs SET queueing_lock = 'k' WHERE status = 'doing'"
        " AND args->>'label' = 'held'",
    )
    log = tmp_path / "process.log"
    worker = start_worker(cloned_database, tmp_path, log)
    try:
        enqueue_with(cloned_database, RETRY_STALLED_NOW, LabelArguments(label="sweep"))
        wait_until(lambda: job_statuses(cloned_database).get("sweep") == "succeeded", "sweep", log)
    finally:
        stop_worker(worker)

    statuses = job_statuses(cloned_database)
    assert statuses["many"] == "failed"
    assert statuses["held"] == "failed"
    assert statuses["once"] in {"todo", "doing", "succeeded"}  # retried, then run by the worker


def test_a_job_of_a_live_worker_is_not_retried(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    # A running job of a worker whose heartbeat is fresh, while a sweep runs in another worker.
    owner_query(cloned_database, "INSERT INTO procrastinate_workers DEFAULT VALUES")
    owner_query(
        cloned_database,
        "INSERT INTO procrastinate_jobs (queue_name, task_name, args, status, attempts,"
        " worker_id, scheduled_at) VALUES ('default', 'tests.busy', '{\"label\": \"alive\"}',"
        " 'doing', 1, (SELECT max(id) FROM procrastinate_workers), now() + interval '1 day')",
    )
    log = tmp_path / "process.log"
    worker = start_worker(cloned_database, tmp_path, log)
    try:
        enqueue_with(cloned_database, RETRY_STALLED_NOW, LabelArguments(label="sweep"))
        wait_until(lambda: job_statuses(cloned_database).get("sweep") == "succeeded", "sweep", log)
    finally:
        stop_worker(worker)

    assert job_statuses(cloned_database)["alive"] == "doing"
    ((attempts,),) = owner_query(
        cloned_database, "SELECT attempts FROM procrastinate_jobs WHERE args->>'label' = 'alive'"
    )
    assert attempts == 1


def application_sessions_in_transaction(database: ClonedDatabase) -> list[tuple[object, ...]]:
    """The sessions of the application role that sit `idle in transaction`.

    Read as the application role: PostgreSQL shows another role's sessions as blank states.
    """
    engine = sa.create_engine(database.application_url)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                sa.text(
                    "SELECT state FROM pg_stat_activity WHERE datname = current_database()"
                    " AND usename = current_user AND pid <> pg_backend_pid()"
                    " AND state LIKE 'idle in transaction%'"
                )
            )
            return [tuple(row) for row in rows]
    finally:
        engine.dispose()


def test_the_check_sees_a_transaction_the_application_role_leaves_open(
    cloned_database: ClonedDatabase,
) -> None:
    engine = sa.create_engine(cloned_database.application_url)
    try:
        with engine.connect() as connection:
            connection.execute(sa.text("SELECT 1"))  # begins a transaction, left open

            assert application_sessions_in_transaction(cloned_database) != []
    finally:
        engine.dispose()


@pytest.mark.req("CASE-TXN-002")
def test_no_transaction_is_open_while_a_job_waits_on_an_external_call(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    log = tmp_path / "process.log"
    worker = start_worker(cloned_database, tmp_path, log)
    try:
        enqueue_with(cloned_database, EXTERNAL_CALL, LabelArguments(label="call"))
        wait_until(lambda: (tmp_path / "call.started").exists(), "the job starting", log)
        # The job is waiting now. A transaction open on its behalf would show as a session
        # `idle in transaction`; the job's own row is `doing`, written by a closed statement.
        waiting = application_sessions_in_transaction(cloned_database)
        assert job_statuses(cloned_database) == {"call": "doing"}
        wait_until(lambda: (tmp_path / "call.finished").exists(), "the job finishing", log)
    finally:
        stop_worker(worker)

    assert waiting == []


EVENT_OF_STATUS = {
    "succeeded": "succeeded",
    "failed": "failed",
    "cancelled": "cancelled",
    "aborted": "aborted",
    "todo": "deferred",
    "doing": "started",
}


def insert_job_last_changed_days_ago(
    database: ClonedDatabase, label: str, status: str, days: int
) -> None:
    """Write a job in `status` whose last event, the one that put it there, is `days` old.

    The values are the test's own constants. A job in the future is never fetched by the worker.
    """
    owner_query(
        database,
        "WITH job AS (INSERT INTO procrastinate_jobs (queue_name, task_name, args, status,"  # noqa: S608
        f" scheduled_at) VALUES ('default', 'tests.busy', '{{\"label\": \"{label}\"}}',"
        f" '{status}', now() + interval '1 day') RETURNING id)"
        " INSERT INTO procrastinate_events (job_id, type, at)"
        f" SELECT id, '{EVENT_OF_STATUS[status]}', now() - make_interval(days => {days}) FROM job",
    )


def test_finished_jobs_are_removed_after_their_delay_and_no_other_job(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    for status in ("succeeded", "failed", "cancelled", "aborted"):
        insert_job_last_changed_days_ago(cloned_database, f"old-{status}", status, OLD_DAYS)
    insert_job_last_changed_days_ago(cloned_database, "recent", "succeeded", 1)
    insert_job_last_changed_days_ago(cloned_database, "waiting", "todo", OLD_DAYS)
    # A running job belongs to a worker that is alive: the retry of stalled jobs leaves it be.
    owner_query(cloned_database, "INSERT INTO procrastinate_workers DEFAULT VALUES")
    insert_job_last_changed_days_ago(cloned_database, "running", "doing", OLD_DAYS)
    owner_query(
        cloned_database,
        "UPDATE procrastinate_jobs SET worker_id = (SELECT max(id) FROM procrastinate_workers)"
        " WHERE status = 'doing'",
    )
    log = tmp_path / "process.log"
    worker = start_worker(cloned_database, tmp_path, log)
    try:
        enqueue_with(cloned_database, REMOVE_FINISHED_NOW, LabelArguments(label="sweep"))
        # The removal ends before its own job is marked done: wait for the job, not the removal.
        wait_until(lambda: job_statuses(cloned_database).get("sweep") == "succeeded", "sweep", log)
    finally:
        stop_worker(worker)

    assert job_statuses(cloned_database) == {
        "sweep": "succeeded",
        "recent": "succeeded",
        "waiting": "todo",
        "running": "doing",
    }


def test_every_table_of_the_migrated_database_is_declared_in_the_retention_registry(
    cloned_database: ClonedDatabase,
) -> None:
    rows = owner_query(
        cloned_database, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )
    tables = {str(name) for (name,) in rows}

    assert undeclared_tables(tables) == set(), "declare each new table's retention (ADR-0079)"
    assert unknown_entries(tables) == set(), "an entry names a table that does not exist"
    assert tables == set(RETENTION_REGISTRY)


def test_a_table_added_without_a_declaration_is_caught(cloned_database: ClonedDatabase) -> None:
    owner_query(cloned_database, "CREATE TABLE invoices (id integer PRIMARY KEY)")
    rows = owner_query(
        cloned_database, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )

    assert undeclared_tables({str(name) for (name,) in rows}) == {"invoices"}
