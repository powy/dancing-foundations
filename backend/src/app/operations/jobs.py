"""The job commands: list the failed and stalled jobs, show one, retry it, cancel it (ADR-0074).

A job is shown as the contract has it (CTR-R22): `id`, `status`, `stalled`, `created_at`, with
the task, the attempts and the names of the arguments. Their values are never shown.
Retrying and canceling go through the engine's own functions. The queue's tables are the
engine's, so the audit event cannot share their transaction: it is written first and says the
operator *asked* (`ops.job_retry_requested`), then the command reports what the engine did and
reads the job again just before, so a job a worker took meanwhile is refused (ADR-0047).
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import assert_never

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.identifiers import new_identifier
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
    QueueManager,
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
    engine: AsyncEngine,
    action: AuditAction,
    job: JobDetail,
    context: OperatorContext,
    operation_id: uuid.UUID,
) -> None:
    """Write the event that says the operator asked, committed before the engine acts."""
    async with unit_of_work(engine) as session:
        await record_event(
            session,
            action,
            operator_actor(),
            None,
            None,
            job_operation_details(context, job.job_id, job.task),
            utc_now(),
            operation_id,
        )


async def _act_on_job(  # noqa: PLR0913 - what one retry or one cancel needs, said once
    engine: AsyncEngine,
    database_url: str,
    job_id: int,
    context: OperatorContext,
    *,
    action: AuditAction,
    allowed: Callable[[JobDetail], bool],
    refusal: str,
    verb: str,
    act: Callable[[QueueManager, JobDetail], Awaitable[JobRetried | JobCanceled | JobNotAllowed]],
    warning: str | None,
    dry_run: bool,
) -> CommandResult:
    """The steps of a retry and of a cancel: check, preview, ask, read again, let the engine act."""
    async with unit_of_work(engine) as session:
        job = await find_job(session, job_id)
    if job is None:
        return refused("no such job")
    if not allowed(job):
        return refused(f"the job is {job.view.status.value}: {refusal}")
    if dry_run:
        document: dict[str, object] = {"ok": True, "dry_run": True, "job_id": job.view.id}
        lines: tuple[str, ...] = (f"would {verb} job {job.view.id} ({job.task})",)
        if warning is not None:
            document["warning"] = warning
            lines = (*lines, warning)
        return CommandResult(DONE_EXIT_CODE, document, lines)
    operation_id = new_identifier()
    await _ask(engine, action, job, context, operation_id)
    # The pool opens first and the job is read again right before the engine acts, so a worker
    # that took the job since is seen as late as possible (the engine does not check it).
    async with open_job_manager(database_url) as manager:
        async with unit_of_work(engine) as session:
            current = await find_job(session, job_id)
        if current is None:
            return refused("the job was removed")
        outcome = await act(manager, current)
    return _outcome(outcome, job, operation_id, warning)


async def retry(
    engine: AsyncEngine, database_url: str, job_id: int, context: OperatorContext, *, dry_run: bool
) -> CommandResult:
    return await _act_on_job(
        engine,
        database_url,
        job_id,
        context,
        action=OPS_JOB_RETRY_REQUESTED,
        allowed=may_retry,
        refusal=(
            "only a failed job, or a running one whose worker is gone (stalled) and that nobody "
            "asked to abort, is retried"
        ),
        verb="retry",
        act=lambda manager, job: retry_job(manager, job, utc_now()),
        warning=RETRY_WARNING,
        dry_run=dry_run,
    )


async def cancel(
    engine: AsyncEngine, database_url: str, job_id: int, context: OperatorContext, *, dry_run: bool
) -> CommandResult:
    return await _act_on_job(
        engine,
        database_url,
        job_id,
        context,
        action=OPS_JOB_CANCEL_REQUESTED,
        allowed=may_cancel,
        refusal=(
            "only a job that has not started is canceled; a running job is not stopped by "
            "this command"
        ),
        verb="cancel",
        act=cancel_job,
        warning=None,
        dry_run=dry_run,
    )


def _outcome(
    outcome: JobRetried | JobCanceled | JobNotAllowed,
    job: JobDetail,
    operation_id: uuid.UUID,
    warning: str | None,
) -> CommandResult:
    match outcome:
        case JobRetried():
            # The engine only put the job back in the queue: a worker runs it later.
            result = "queued again"
            line = (
                f"job {job.view.id} queued again, not done yet: `jobs show {job.view.id}` says "
                f"how it ends (operation {operation_id})"
            )
        case JobCanceled():
            result = "cancel done"
            line = f"cancel of job {job.view.id} done (operation {operation_id})"
        case JobNotAllowed(reason=reason):
            return refused(f"the engine did not change job {job.view.id}: {reason}")
        case unreachable:
            assert_never(unreachable)
    document: dict[str, object] = {
        "ok": True,
        "job_id": job.view.id,
        "operation_id": operation_id,
        "result": result,
    }
    if warning is None:
        return CommandResult(DONE_EXIT_CODE, document, (line,))
    return CommandResult(DONE_EXIT_CODE, {**document, "warning": warning}, (line, warning))
