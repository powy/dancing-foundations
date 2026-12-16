"""A job as shown outside the engine: the contract's five statuses and the `stalled` flag.

Wherever a job is shown (a command's output, later a route), its status is one of `pending`,
`running`, `succeeded`, `failed`, `canceled`; `stalled` is a boolean on a running job whose
worker is gone; its identifier is opaque text (ADR-0123 point 3, CTR-R22, `contract/behavior-cases.md`).
Procrastinate's words never leave this module: `job_status` is the one function that maps them.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from procrastinate.jobs import Status


class JobStatus(StrEnum):
    """The statuses a job has outside the engine, as written in the contract."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


# Every word of the engine has an entry; a test fails when a new version adds a word without one.
# `aborting` is the library's legacy word for a job being stopped: it is still running. `aborted`
# is a job stopped on request, which is what the contract calls canceled.
ENGINE_STATUSES: dict[Status, JobStatus] = {
    Status.TODO: JobStatus.PENDING,
    Status.DOING: JobStatus.RUNNING,
    Status.SUCCEEDED: JobStatus.SUCCEEDED,
    Status.FAILED: JobStatus.FAILED,
    Status.CANCELLED: JobStatus.CANCELED,
    Status.ABORTING: JobStatus.RUNNING,
    Status.ABORTED: JobStatus.CANCELED,
}


def job_status(engine_status: str | Status) -> JobStatus:
    """The contract's status for the engine's; raises ValueError for a word the engine lacks."""
    return ENGINE_STATUSES[Status(engine_status)]


@dataclass(frozen=True)
class JobView:
    """The fields every surface that shows a job has; a surface may add its own."""

    id: str
    status: JobStatus
    stalled: bool
    created_at: datetime


def job_view(
    *, job_id: int | str, engine_status: str | Status, stalled: bool, created_at: datetime
) -> JobView:
    """A job as shown outside the engine; `stalled` is kept only for a running job."""
    status = job_status(engine_status)
    return JobView(
        id=str(job_id),
        status=status,
        stalled=stalled and status is JobStatus.RUNNING,
        created_at=created_at,
    )
