"""The task interface: declare a task, enqueue it in the caller's transaction (ADR-0053).

The rest of the application knows this module, never Procrastinate. A task is declared with
the typed model of its arguments, which carry identifiers only (ADR-0052); `enqueue` needs the
caller's session, so a job cannot be written outside the business transaction.
"""

from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.tasks.queue import insert_job

# A task's name is its identity in the queue: lower-case words joined by dots or underscores.
TaskName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")]


@dataclass(frozen=True)
class TaskDefinition[Arguments: BaseModel]:
    """A task: its name and the typed, immutable model its arguments are parsed into."""

    name: TaskName
    arguments: type[Arguments]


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
        queueing_lock=queueing_lock,
    )
    if job_id is None:
        # Only a queueing key can refuse a job, so one was given.
        assert queueing_lock is not None  # noqa: S101
        return AlreadyQueued(queueing_lock)
    return Enqueued(job_id)
