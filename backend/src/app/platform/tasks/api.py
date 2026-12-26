"""The task interface: declare a task, enqueue it in the caller's transaction (ADR-0053).

The rest of the application knows this module, never Procrastinate. A task is declared with
the typed model of its arguments, which carry identifiers only (ADR-0052); `enqueue` needs the
caller's session, so a job cannot be written outside the business transaction.
"""

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.tasks import (
    operations,  # noqa: F401 - registers the queue's upkeep tasks
    purges,  # noqa: F401 - registers the purges of the retention registry
)
from app.platform.tasks.administration import (
    JobCanceled,
    JobDetail,
    JobNotAllowed,
    JobRetried,
    QueueFigures,
    QueueManager,
    cancel_job,
    cancel_refusal,
    find_job,
    list_jobs,
    queue_figures,
    retry_job,
    retry_refusal,
)
from app.platform.tasks.queue import insert_job, open_job_manager, register_handler, run_worker
from app.platform.tasks.status import JobStatus, JobView, job_status, job_view

__all__ = [
    "AlreadyQueued",
    "JobCanceled",
    "JobDetail",
    "JobNotAllowed",
    "JobRetried",
    "QueueFigures",
    "QueueManager",
    "Enqueued",
    "JobStatus",
    "JobView",
    "TaskDefinition",
    "TaskRun",
    "cancel_job",
    "cancel_refusal",
    "enqueue",
    "find_job",
    "job_status",
    "job_view",
    "list_jobs",
    "open_job_manager",
    "queue_figures",
    "retry_job",
    "retry_refusal",
    "register_task",
    "run_worker",
]

logger = logging.getLogger(__name__)

# A task's name is its identity in the queue: lower-case words joined by dots or underscores.
TASK_NAME = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*")
MAX_TASK_NAME_LENGTH = 128  # the width of the queue's column
TaskName = Annotated[str, StringConstraints(pattern=TASK_NAME.pattern)]


@dataclass(frozen=True)
class TaskDefinition[Arguments: BaseModel]:
    """A task: its name and the typed, immutable model its arguments are parsed into."""

    name: TaskName
    arguments: type[Arguments]

    def __post_init__(self) -> None:
        """Refuse a name the queue cannot hold and a model that is not immutable."""
        if not TASK_NAME.fullmatch(self.name) or len(self.name) > MAX_TASK_NAME_LENGTH:
            raise ValueError(f"not a valid task name: {self.name!r}")
        if not self.arguments.model_config.get("frozen"):
            raise ValueError("the arguments of a task are an immutable (frozen) model")


@dataclass(frozen=True)
class Enqueued:
    """The job was written; it becomes visible, and runnable, when the caller's transaction commits."""

    job_id: int


@dataclass(frozen=True)
class AlreadyQueued:
    """A job with the same queueing key is already pending: a normal outcome, nothing was written."""

    queueing_lock: str


async def enqueue[Arguments: BaseModel](
    session: AsyncSession,
    task: TaskDefinition[Arguments],
    arguments: Arguments,
    *,
    lock: str | None = None,
    queueing_lock: str | None = None,
) -> Enqueued | AlreadyQueued:
    """Write the job of `task` on the connection of `session`, inside its transaction.

    Never commits, rolls back or closes: the caller owns the transaction (ADR-0072). Workers
    are notified at commit. `lock` keeps two runs for the same subject from overlapping;
    `queueing_lock` refuses a second job while one is pending, which returns `AlreadyQueued`
    and leaves the transaction usable. Any other failure is raised and fails the operation.
    """
    # Parsed again here, so a model built without validation never reaches the queue.
    checked = task.arguments.model_validate(arguments.model_dump())
    job_id = await insert_job(
        session,
        task_name=task.name,
        arguments=checked.model_dump(mode="json"),
        lock=lock,
        # The library's unique index covers every task: the key is scoped to this one.
        queueing_lock=None if queueing_lock is None else f"{task.name}:{queueing_lock}",
    )
    if job_id is None:
        # Only a queueing key refuses a job: the caller's, or the task's own, as the upkeep
        # tasks have (`operations.py`), which is then named after the task.
        return AlreadyQueued(task.name if queueing_lock is None else queueing_lock)
    return Enqueued(job_id)


@dataclass(frozen=True)
class TaskRun:
    """Which attempt a task body is: a failure of the last one is final, nothing retries it."""

    attempt: int
    is_last_attempt: bool


def register_task[Arguments: BaseModel](  # noqa: PLR0913 - the task's own declaration
    task: TaskDefinition[Arguments],
    handler: Callable[[Arguments, TaskRun], Awaitable[None]],
    *,
    retries: int = 0,
    backoff_base_seconds: int = 2,
    periodic_cron: str | None = None,
    give_up: Callable[[Arguments], Awaitable[None]] | None = None,
    no_retry_reason: str | None = None,
) -> None:
    """Make the worker run `handler` for the jobs of `task`; an exception retries the job.

    The arguments are parsed into the task's model before the handler runs (ADR-0047). The
    handler must be idempotent: a job can run again after a crash or a retry (ADR-0052). A
    job is retried up to `retries` times, waiting `backoff_base_seconds ** n` seconds before
    retry n. With `periodic_cron` the worker runs it on that schedule: its arguments model then
    has the one field `timestamp: int`, the tick's time. Call it at import, once per task: the worker knows the tasks its imports register.

    `give_up` ends what a job leaves behind (a row waiting for it, an event to write) when its
    worker died on the last attempt, so the handler could not do it. It must be idempotent: the
    handler may have done it just before the worker died, and a call that raises is made again.

    `no_retry_reason` is for a task whose failure is final: its last attempt ended the work, so a
    failed job run again would succeed and do nothing. An operator who asks to retry one is
    refused with this sentence, which says what to do instead (ADR-0219). Without it, a failed job
    can be retried.
    """

    async def run(raw: dict[str, Any], attempt: int, is_last_attempt: bool) -> None:  # noqa: FBT001
        await handler(task.arguments.model_validate(raw), TaskRun(attempt, is_last_attempt))

    async def give_up_raw(raw: dict[str, Any]) -> None:
        assert give_up is not None  # noqa: S101 - only registered below when there is one
        try:
            arguments = task.arguments.model_validate(raw)
        except ValidationError:
            # No later call could read them either: the job ends with nothing more done.
            logger.error("a job of %s is given up with arguments it cannot read", task.name)  # noqa: TRY400
            return
        await give_up(arguments)

    register_handler(
        task.name,
        run,
        retries=retries,
        backoff_base_seconds=backoff_base_seconds,
        periodic_cron=periodic_cron,
        give_up=None if give_up is None else give_up_raw,
        no_retry_reason=no_retry_reason,
    )
