"""The queue's own upkeep: the retry of stalled jobs and the removal of old finished ones.

Both are periodic tasks of the worker, with a queueing lock so that no second run waits behind
a pending one (ADR-0080 point 7, ADR-0079); the lock does not stop a run beside a running one,
so each run is short. Neither holds a transaction while it waits: each is one statement or
one short call per job on the worker's pool, and neither calls a service. The retry also runs the
`give_up` of the task of a job it ends (ADR-0218), a short write on a connection of its own.
Their arguments are plain numbers; a periodic call passes only the tick's time.

Importing this module registers the tasks on the queue's app: `api.py` imports it, so every
process that knows the task interface, the worker included, has them.
"""

import datetime as dt
import logging
from dataclasses import dataclass

from procrastinate import JobContext
from procrastinate.exceptions import ConnectorException, UniqueViolation
from procrastinate.jobs import Job, Status
from procrastinate.manager import JobManager
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import load_settings
from app.core.database import create_database_engine, create_session_factory
from app.core.retention import FINISHED_JOBS_RETENTION_DAYS, IDEMPOTENCY_WINDOW
from app.platform.tasks.queue import RegisteredTask, app, registered_task

logger = logging.getLogger(__name__)

RETRY_STALLED_JOBS = "platform.tasks.retry_stalled_jobs"
REMOVE_FINISHED_JOBS = "platform.tasks.remove_finished_jobs"

# Every minute: a killed worker's job waits at most this long, plus the delay below.
RETRY_STALLED_CRON = "* * * * *"
# Daily, at a quiet hour; a few minutes off the hour so projects do not all start at once.
REMOVE_FINISHED_CRON = "17 3 * * *"

# A worker whose heartbeat stopped for this long is dead (the library's own default, which a
# starting worker also uses to remove the rows of dead workers).
STALLED_AFTER_SECONDS = 30
# How many attempts of a stalled job may have ended before it is given up (ADR-0218), for a task
# that declares no retries: a dead worker is not a failure of the task, so its job runs again.
DEFAULT_STALLED_RETRIES = 3
# And at most, whatever the task declares (ADR-0218): a job that kills its worker would kill each next one.
MAX_STALLED_RETRIES = 10
HOURS_PER_DAY = 24
SECONDS_PER_HOUR = 3600


@dataclass(frozen=True)
class StalledOutcome:
    """The ids of the stalled jobs sent back to the queue, and of those ended as failed."""

    retried: tuple[int, ...]
    failed: tuple[int, ...]


def stalled_retries(task: RegisteredTask | None) -> int:
    """How many attempts of the task's job may have ended for a stalled one to run again."""
    if task is None or task.retries == 0:
        return DEFAULT_STALLED_RETRIES
    return min(task.retries, MAX_STALLED_RETRIES)


async def _give_up(task: RegisteredTask | None, job: Job) -> bool:
    """End what the job's task leaves behind; False when that failed and must be tried again."""
    if task is None or task.give_up is None:
        return True
    try:
        await task.give_up(job.task_kwargs)
    except Exception:
        logger.exception("could not give up stalled job %s of %s", job.id, job.task_name)
        return False
    return True


async def retry_stalled(manager: JobManager, *, seconds_since_heartbeat: float) -> StalledOutcome:
    """Send back to the queue the jobs of workers that stopped, a bounded number of times.

    The retry is safe because every task is idempotent (ADR-0052). A job whose worker died on
    the last attempt its task allows (`stalled_retries`) is ended as failed instead, once its
    task has given it up; when the task cannot, the job is left for the next sweep. A job whose
    queueing key a newer job holds could never be put back: it ends as failed too, and is not
    given up, since the newer job does its work (on its last attempt, it is given up like any
    other). One job's failure does not stop the others.
    """
    retried: list[int] = []
    failed: list[int] = []
    for job in await manager.get_stalled_jobs(seconds_since_heartbeat=seconds_since_heartbeat):
        if job.id is None:
            continue
        task = registered_task(job.task_name)
        try:
            # `attempts` counts the attempts that ended: the one the worker died in is one more.
            if job.attempts >= stalled_retries(task):
                if not await _give_up(task, job):
                    continue
                await manager.finish_job(job, Status.FAILED, delete_job=False)
                failed.append(job.id)
            else:
                await manager.retry_job(job)
                retried.append(job.id)
        except UniqueViolation:
            # A newer job holds the key: this one ends, which also frees its lock.
            await manager.finish_job(job, Status.FAILED, delete_job=False)
            failed.append(job.id)
        except ConnectorException:
            # The job changed under us (a worker finished it): leave it, go on with the rest.
            logger.warning("could not retry stalled job %d, left as it is", job.id)
    return StalledOutcome(retried=tuple(retried), failed=tuple(failed))


async def remove_finished(manager: JobManager, *, retention_hours: int) -> None:
    """Delete the jobs that ended more than `retention_hours` ago, whatever way they ended.

    A job still waiting, running, or retryable has no end, so it is never deleted.
    """
    await manager.delete_old_jobs(
        nb_hours=retention_hours,
        include_failed=True,
        include_cancelled=True,
        include_aborted=True,
    )


@app.periodic(cron=RETRY_STALLED_CRON)
@app.task(name=RETRY_STALLED_JOBS, queueing_lock=RETRY_STALLED_JOBS, pass_context=True)
async def retry_stalled_jobs(
    context: JobContext,
    timestamp: int,
    seconds_since_heartbeat: float = STALLED_AFTER_SECONDS,
) -> None:
    """Retry the jobs a killed worker left running (ADR-0080, point 7)."""
    outcome = await retry_stalled(
        context.app.job_manager, seconds_since_heartbeat=seconds_since_heartbeat
    )
    if outcome.retried:
        logger.warning("sent back stalled jobs to the queue: %s", outcome.retried)
    if outcome.failed:
        logger.error("ended stalled jobs as failed: %s", outcome.failed)


@app.periodic(cron=REMOVE_FINISHED_CRON)
@app.task(name=REMOVE_FINISHED_JOBS, queueing_lock=REMOVE_FINISHED_JOBS, pass_context=True)
async def remove_finished_jobs(
    context: JobContext,
    timestamp: int,
    retention_hours: int = FINISHED_JOBS_RETENTION_DAYS * HOURS_PER_DAY,
) -> None:
    """Delete the finished jobs older than their retention (ADR-0079)."""
    await remove_finished(context.app.job_manager, retention_hours=retention_hours)


# The counters of the rate limiter hold an address fingerprint and an email fingerprint, which are
# personal data: the rows of a window that ended a day ago are removed daily (ADR-0079, ADR-0085).
PURGE_RATE_LIMIT_COUNTERS = "platform.tasks.purge_rate_limit_counters"
PURGE_RATE_LIMIT_CRON = "37 3 * * *"
# The function removes at most this many rows per call; a run stops after `MAX_PURGE_BATCHES`
# calls, so it stays short and the next day's run goes on (ADR-0080 point 4).
PURGE_BATCH_SIZE = 10000
MAX_PURGE_BATCHES = 100


async def purge_rate_limit_counters_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Remove the counters whose window ended over a day ago, one short transaction per batch."""
    total = 0
    for _ in range(MAX_PURGE_BATCHES):
        async with session_factory() as session, session.begin():
            result = await session.execute(
                text("SELECT purge_rate_limit_counters(:size)"), {"size": PURGE_BATCH_SIZE}
            )
            removed = int(result.scalar_one())
        total += removed
        if removed < PURGE_BATCH_SIZE:
            break
    return total


@app.periodic(cron=PURGE_RATE_LIMIT_CRON)
@app.task(name=PURGE_RATE_LIMIT_COUNTERS, queueing_lock=PURGE_RATE_LIMIT_COUNTERS)
async def purge_rate_limit_counters(timestamp: int) -> None:
    """Delete the rate-limit counters past their retention; idempotent by nature."""
    engine = create_database_engine(load_settings())
    try:
        removed = await purge_rate_limit_counters_in_batches(create_session_factory(engine))
    finally:
        await engine.dispose()
    logger.info("purged %d rate-limit counters", removed)


# An exchange with a provider lives 10 minutes (ADR-0017); its row is removed a day after it
# expired, whether it was used or not (ADR-0079). Expiry is checked when a return is read, so the
# purge only keeps the table small.
PURGE_OIDC_EXCHANGES = "platform.tasks.purge_oidc_exchanges"
PURGE_OIDC_EXCHANGES_CRON = "47 3 * * *"
OIDC_EXCHANGE_DOOMED = text(
    "DELETE FROM oidc_exchanges WHERE state_hash IN ("
    "SELECT state_hash FROM oidc_exchanges"
    " WHERE expires_at < clock_timestamp() - interval '24 hours'"
    " ORDER BY expires_at LIMIT :size)"
)


async def purge_oidc_exchanges_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Remove the exchanges that expired over a day ago, one short transaction per batch."""
    total = 0
    for _ in range(MAX_PURGE_BATCHES):
        async with session_factory() as session, session.begin():
            result = await session.execute(OIDC_EXCHANGE_DOOMED, {"size": PURGE_BATCH_SIZE})
            removed = int(result.rowcount)  # type: ignore[attr-defined]
        total += removed
        if removed < PURGE_BATCH_SIZE:
            break
    return total


@app.periodic(cron=PURGE_OIDC_EXCHANGES_CRON)
@app.task(name=PURGE_OIDC_EXCHANGES, queueing_lock=PURGE_OIDC_EXCHANGES)
async def purge_oidc_exchanges(timestamp: int) -> None:
    """Delete the exchanges with a provider past their retention; idempotent by nature."""
    engine = create_database_engine(load_settings())
    try:
        removed = await purge_oidc_exchanges_in_batches(create_session_factory(engine))
    finally:
        await engine.dispose()
    logger.info("purged %d identity provider exchanges", removed)


# An idempotency key protects a request for 24 hours (ADR-0068); its row is removed after that
# window, once complete. A key still in progress is never removed (ADR-0079). The window is checked
# when a key is read, so the purge only keeps the table small.
PURGE_IDEMPOTENCY_KEYS = "platform.tasks.purge_idempotency_keys"
PURGE_IDEMPOTENCY_KEYS_CRON = "57 3 * * *"
IDEMPOTENCY_KEY_DOOMED = text(
    "DELETE FROM idempotency_keys WHERE (account_id, key) IN ("
    "SELECT account_id, key FROM idempotency_keys"
    " WHERE state = 'complete' AND created_at < clock_timestamp() - make_interval(hours => :hours)"
    " ORDER BY created_at LIMIT :size)"
)


async def purge_idempotency_keys_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    window: dt.timedelta = IDEMPOTENCY_WINDOW,
) -> int:
    """Remove the finished keys older than `window`, one short transaction per batch."""
    total = 0
    hours = int(window.total_seconds() // SECONDS_PER_HOUR)
    for _ in range(MAX_PURGE_BATCHES):
        async with session_factory() as session, session.begin():
            result = await session.execute(
                IDEMPOTENCY_KEY_DOOMED, {"size": PURGE_BATCH_SIZE, "hours": hours}
            )
            removed = int(result.rowcount)  # type: ignore[attr-defined]
        total += removed
        if removed < PURGE_BATCH_SIZE:
            break
    return total


@app.periodic(cron=PURGE_IDEMPOTENCY_KEYS_CRON)
@app.task(name=PURGE_IDEMPOTENCY_KEYS, queueing_lock=PURGE_IDEMPOTENCY_KEYS)
async def purge_idempotency_keys(timestamp: int) -> None:
    """Delete the idempotency keys past their window; idempotent by nature."""
    engine = create_database_engine(load_settings())
    try:
        removed = await purge_idempotency_keys_in_batches(create_session_factory(engine))
    finally:
        await engine.dispose()
    logger.info("purged %d idempotency keys", removed)
