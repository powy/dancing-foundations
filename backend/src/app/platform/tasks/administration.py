"""What an operator does with the queue: look at jobs, retry a failed one, cancel a waiting one (ADR-0074).

Reading is plain `SELECT`s on the session the caller opened: the operator sees a job as the
contract has it (`JobView`: five statuses, a `stalled` flag, an opaque identifier, `created_at`),
with the names of its arguments and never their values. Changing a job goes through the engine's
own functions (`retry`, `cancel`), never its tables, with the semantics of the ADR:

| Command | Guarantee |
| --- | --- |
| retry | Only from `failed`, unless the task says its failure is final, or from `running` when the worker is gone (`stalled`); a job whose worker is alive is refused, so a slow job is not run twice. |
| cancel | Only a job that has not started: `pending`. A running job is not stopped; no implicit rollback. |

A retry runs the task again: its effects are handled by the task's idempotency (ADR-0052), and a
provider remembers an idempotency key for a limited time (ADR-0053), so a retry after that time
may repeat an external effect, such as a second email. The command says so before it retries.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Any

from procrastinate.exceptions import ConnectorException, UniqueViolation
from procrastinate.manager import JobManager
from psycopg.errors import RaiseException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.tasks.operations import STALLED_AFTER_SECONDS
from app.platform.tasks.queue import registered_task
from app.platform.tasks.status import JobStatus, JobView, job_view

# What the engine gives to change a job: the rest of the application names it, never imports it.
QueueManager = JobManager

# A running job whose worker is gone or has not beaten its heart lately, as the engine counts
# it (`STALLED_AFTER_SECONDS`); the table is always aliased `j`.
_STALLED = """(j.status = 'doing' AND (
    j.worker_id IS NULL OR NOT EXISTS (
      SELECT 1 FROM procrastinate_workers w
      WHERE w.id = j.worker_id
        AND w.last_heartbeat > now() - make_interval(secs => :stalled_after)
    )
  ))"""

# One statement for every read: the engine's words are mapped by `job_view`, in one place.
# `created_at` is when the job was deferred, from the engine's events; a job whose events were
# removed shows its scheduled time.
_SELECT_JOBS = """
SELECT
  j.id, j.task_name, j.queue_name, j.status::text AS status, j.attempts, j.abort_requested,
  j.scheduled_at, j.args,
  COALESCE(
    (SELECT min(e.at) FROM procrastinate_events e WHERE e.job_id = j.id AND e.type = 'deferred'),
    j.scheduled_at
  ) AS created_at,
  {STALLED} AS stalled
FROM procrastinate_jobs j
"""


@dataclass(frozen=True)
class JobDetail:
    """A job for an operator: the contract's view, and what helps to decide what to do."""

    view: JobView
    task: str
    queue: str
    attempts: int
    abort_requested: bool
    scheduled_at: dt.datetime | None
    argument_names: tuple[str, ...]

    @property
    def job_id(self) -> int:
        """The engine's own number, which the engine's functions take."""
        return int(self.view.id)


@dataclass(frozen=True)
class QueueFigures:
    """What diagnostics reports of the queue: counts by status, the oldest waiting job."""

    pending: int
    running: int
    failed: int
    stalled: int
    oldest_pending_at: dt.datetime | None


@dataclass(frozen=True)
class JobRetried:
    """The engine put the job back in the queue."""


@dataclass(frozen=True)
class JobCanceled:
    """The engine canceled the job before it started."""


@dataclass(frozen=True)
class JobNotAllowed:
    """The engine was not asked, or refused: nothing was changed, and `reason` says why."""

    reason: str


def _detail(row: dict[str, Any]) -> JobDetail:
    return JobDetail(
        view=job_view(
            job_id=row["id"],
            engine_status=row["status"],
            stalled=row["stalled"],
            created_at=row["created_at"],
        ),
        task=row["task_name"],
        queue=row["queue_name"],
        attempts=row["attempts"],
        abort_requested=row["abort_requested"],
        scheduled_at=row["scheduled_at"],
        argument_names=tuple(sorted(row["args"])),
    )


async def list_jobs(
    session: AsyncSession, *, failed: bool, stalled: bool, limit: int
) -> list[JobDetail]:
    """The failed jobs and the stalled ones asked for, newest first, `limit` of them in all."""
    conditions = []
    if failed:
        conditions.append("j.status = 'failed'")
    if stalled:
        conditions.append(_STALLED)
    if not conditions:
        return []
    statement = text(
        _SELECT_JOBS.replace("{STALLED}", _STALLED)
        + f" WHERE {' OR '.join(conditions)} ORDER BY j.id DESC LIMIT :limit"  # noqa: S608 - fixed fragments, no input
    )
    rows = await session.execute(
        statement, {"stalled_after": STALLED_AFTER_SECONDS, "limit": limit}
    )
    return [_detail(row._asdict()) for row in rows]


async def find_job(session: AsyncSession, job_id: int) -> JobDetail | None:
    statement = text(
        _SELECT_JOBS.replace("{STALLED}", _STALLED) + " WHERE j.id = :job_id"  # noqa: S608 - fixed
    )
    row = (
        await session.execute(statement, {"stalled_after": STALLED_AFTER_SECONDS, "job_id": job_id})
    ).first()
    return None if row is None else _detail(row._asdict())


async def queue_figures(session: AsyncSession) -> QueueFigures:
    """Counts by status and the age of the oldest waiting job, in one statement."""
    statement = text(
        f"""
        SELECT
          count(*) FILTER (WHERE j.status = 'todo') AS pending,
          count(*) FILTER (WHERE j.status = 'doing') AS running,
          count(*) FILTER (WHERE j.status = 'failed') AS failed,
          count(*) FILTER (WHERE {_STALLED}) AS stalled,
          min(j.scheduled_at) FILTER (WHERE j.status = 'todo') AS oldest_pending_at
        FROM procrastinate_jobs j
        """  # noqa: S608 - fixed fragments, no input
    )
    row = (await session.execute(statement, {"stalled_after": STALLED_AFTER_SECONDS})).one()
    return QueueFigures(
        pending=row.pending,
        running=row.running,
        failed=row.failed,
        stalled=row.stalled,
        oldest_pending_at=row.oldest_pending_at,
    )


def retry_refusal(job: JobDetail) -> str | None:
    """Why the job cannot be retried, or None when it can.

    It must be a failed job, or a running one whose worker is gone and that nobody asked to abort.
    The engine itself accepts any running job and puts a job asked to abort back as `failed`
    rather than `todo`, so those two are refused here (ADR-0074, point 4). A failed job is also
    refused when its task says that its failure is final (ADR-0219); a stalled one has not failed
    yet.
    """
    if job.abort_requested or not (job.view.status is JobStatus.FAILED or job.view.stalled):
        return (
            "only a failed job, or a running one whose worker is gone (stalled) and that nobody "
            "asked to abort, is retried"
        )
    task = registered_task(job.task)
    # The upkeep tasks, and a task this version no longer has, declare nothing: they are retried.
    if job.view.stalled or task is None:
        return None
    return task.no_retry_reason


def cancel_refusal(job: JobDetail) -> str | None:
    """Why the job cannot be canceled, or None when no worker has taken it."""
    if job.view.status is not JobStatus.PENDING:
        return (
            "only a job that has not started is canceled; a running job is not stopped by "
            "this command"
        )
    return None


async def retry_job(
    manager: JobManager, job: JobDetail, now: dt.datetime
) -> JobRetried | JobNotAllowed:
    """Ask the engine to run the job again at once; the precondition is checked again here.

    The check and the engine's call are two steps on two connections, so a worker that takes a
    stalled job in between is not seen: the window is the time of one round trip, and the caller
    reads the job just before. Nor is the sweep ending the job as failed in that window: the job of
    a task whose failure is final then runs again and does nothing. A newer job holding the queueing
    key refuses the retry, which the engine reports as a unique violation; an outage is raised, not
    returned.
    """
    if (refusal := retry_refusal(job)) is not None:
        return JobNotAllowed(refusal)
    try:
        await manager.retry_job_by_id_async(job.job_id, now)
    except UniqueViolation:
        return JobNotAllowed("a newer job holds the queueing key of this one")
    except ConnectorException as error:
        # The connector wraps every driver error the same way: only the function's own `RAISE`
        # (the job is gone or in another status) is a refusal; anything else is an outage.
        if not isinstance(error.__cause__, RaiseException):
            raise
        return JobNotAllowed("the engine refused: the job changed state meanwhile")
    return JobRetried()


async def cancel_job(manager: JobManager, job: JobDetail) -> JobCanceled | JobNotAllowed:
    """Ask the engine to cancel a job that has not started; it refuses one a worker took since."""
    if (refusal := cancel_refusal(job)) is not None:
        return JobNotAllowed(refusal)
    if not await manager.cancel_job_by_id_async(job.job_id, abort=False):
        return JobNotAllowed("a worker took the job meanwhile")
    return JobCanceled()
