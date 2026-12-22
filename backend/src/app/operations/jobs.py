"""The job commands: list the failed and stalled jobs, show one, retry it, cancel it (ADR-0074).

A job is shown as the contract has it (CTR-R22): `id`, `status`, `stalled`, `created_at`, with
the task, the attempts and the names of the arguments. Their values are never shown.
Retrying and canceling go through the engine's own functions. The queue's tables are the
engine's, so the audit event cannot share their transaction: it is written first and says the
operator *asked* (`ops.job_retry_requested`), then the command reports what the engine did and
reads the job again just before, so a job a worker took meanwhile is refused (ADR-0047).
"""

from typing import assert_never

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.operator import OperatorContext
from app.core.unit_of_work import unit_of_work
from app.operations.result import DONE_EXIT_CODE, CommandResult, instant_text, refused
from app.platform.audit.api import (
    OPS_JOB_CANCEL_REQUESTED,
    OPS_JOB_RETRY_REQUESTED,
    AuditAction,
    job_operation_details,
    operator_actor,
    record_event,
)
from app.platform.tasks.api import (
    JobCanceled,
    JobDetail,
    JobNotAllowed,
    JobRetried,
    cancel_job,
    find_job,
    list_jobs,
    may_cancel,
    may_retry,
    open_job_manager,
    retry_job,
)

# What a retry may repeat, said before it runs (ADR-0074, point 4).
RETRY_WARNING = (
    "a retry runs the task again: its own idempotency protects what it wrote, but a provider "
    "remembers an idempotency key for a limited time, so a retry after that time may repeat an "
    "external effect, such as a second email"
)


def _document(job: JobDetail) -> dict[str, object]:
    return {
        "id": job.view.id,
        "status": job.view.status.value,
        "stalled": job.view.stalled,
        "created_at": job.view.created_at,
        "task": job.task,
        "queue": job.queue,
        "attempts": job.attempts,
        "abort_requested": job.abort_requested,
        "scheduled_at": job.scheduled_at,
        "argument_names": list(job.argument_names),
    }


def _line(job: JobDetail) -> str:
    stalled = " stalled" if job.view.stalled else ""
    return (
        f"{job.view.id:>8}  {job.view.status.value}{stalled}  {job.task}  "
        f"attempts {job.attempts}  created {instant_text(job.view.created_at)}"
    )


async def list_failed_or_stalled(
    engine: AsyncEngine, *, failed: bool, stalled: bool, limit: int
) -> CommandResult:
    async with unit_of_work(engine) as session:
        jobs = await list_jobs(session, failed=failed, stalled=stalled, limit=limit)
    lines = tuple(_line(job) for job in jobs) or ("no job",)
    return CommandResult(
        DONE_EXIT_CODE, {"ok": True, "jobs": [_document(job) for job in jobs]}, lines
    )


async def show(engine: AsyncEngine, job_id: int) -> CommandResult:
    async with unit_of_work(engine) as session:
        job = await find_job(session, job_id)
    if job is None:
        return refused("no such job")
    details = (
        _line(job),
        f"  queue {job.queue}, scheduled {instant_text(job.scheduled_at)}, "
        f"abort requested: {job.abort_requested}",
        f"  arguments (names only): {', '.join(job.argument_names) or '-'}",
    )
    return CommandResult(DONE_EXIT_CODE, {"ok": True, "job": _document(job)}, details)


async def _ask(
    engine: AsyncEngine, action: AuditAction, job: JobDetail, context: OperatorContext
) -> None:
    """Write the event that says the operator asked, committed before the engine acts."""
    async with unit_of_work(engine) as session:
        await record_event(
            session,
            action,
            operator_actor(),
            None,
            None,
            job_operation_details(context, int(job.view.id), job.task),
            utc_now(),
        )


async def retry(
    engine: AsyncEngine, database_url: str, job_id: int, context: OperatorContext, *, dry_run: bool
) -> CommandResult:
    async with unit_of_work(engine) as session:
        job = await find_job(session, job_id)
    if job is None:
        return refused("no such job")
    if not may_retry(job):
        return refused(
            f"the job is {job.view.status.value}: only a failed job, or a running one whose "
            "worker is gone (stalled), is retried"
        )
    if dry_run:
        return CommandResult(
            DONE_EXIT_CODE,
            {"ok": True, "dry_run": True, "job_id": job.view.id, "warning": RETRY_WARNING},
            (f"would retry job {job.view.id} ({job.task})", RETRY_WARNING),
        )
    await _ask(engine, OPS_JOB_RETRY_REQUESTED, job, context)
    # Read again just before acting: a worker may have taken the job since.
    async with unit_of_work(engine) as session:
        current = await find_job(session, job_id)
    if current is None:
        return refused("the job was removed")
    async with open_job_manager(database_url) as manager:
        outcome = await retry_job(manager, current, utc_now())
    return _outcome(outcome, job, "retried", RETRY_WARNING)


async def cancel(
    engine: AsyncEngine, database_url: str, job_id: int, context: OperatorContext, *, dry_run: bool
) -> CommandResult:
    async with unit_of_work(engine) as session:
        job = await find_job(session, job_id)
    if job is None:
        return refused("no such job")
    if not may_cancel(job):
        return refused(
            f"the job is {job.view.status.value}: only a job that has not started is canceled; "
            "a running job is not stopped by this command"
        )
    if dry_run:
        return CommandResult(
            DONE_EXIT_CODE,
            {"ok": True, "dry_run": True, "job_id": job.view.id},
            (f"would cancel job {job.view.id} ({job.task})",),
        )
    await _ask(engine, OPS_JOB_CANCEL_REQUESTED, job, context)
    async with unit_of_work(engine) as session:
        current = await find_job(session, job_id)
    if current is None:
        return refused("the job was removed")
    async with open_job_manager(database_url) as manager:
        outcome = await cancel_job(manager, current)
    return _outcome(outcome, job, "canceled", None)


def _outcome(
    outcome: JobRetried | JobCanceled | JobNotAllowed,
    job: JobDetail,
    verb: str,
    warning: str | None,
) -> CommandResult:
    match outcome:
        case JobRetried() | JobCanceled():
            lines = (f"job {job.view.id} {verb}",) + ((warning,) if warning else ())
            document: dict[str, object] = {"ok": True, "job_id": job.view.id, "result": verb}
            if warning:
                document["warning"] = warning
            return CommandResult(DONE_EXIT_CODE, document, lines)
        case JobNotAllowed(status=status):
            return refused(f"the job is now {status.value}: the engine did not change it")
        case unreachable:
            assert_never(unreachable)
