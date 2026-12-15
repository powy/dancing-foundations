"""Helpers of the tests that run the worker as a real process (`tests/worker_entry.py`)."""

import asyncio
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from pydantic import BaseModel, ConfigDict

from app.platform.tasks.api import TaskDefinition, enqueue

START_TIMEOUT_SECONDS = 30.0
EXIT_TIMEOUT_SECONDS = 20.0
SHUTDOWN_TIMEOUT_SECONDS = 4


class LabelArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str


def worker_command(markers: Path) -> list[str]:
    entry = Path(__file__).parent / "worker_entry.py"
    return [sys.executable, str(entry), str(markers)]


def start_worker(
    database: ClonedDatabase,
    markers: Path,
    log: Path,
    extra_environment: dict[str, str] | None = None,
) -> subprocess.Popen[bytes]:
    environment = {
        "APP_ENVIRONMENT": "test",
        "APP_DATABASE_URL": database.application_url,
        "APP_SHUTDOWN_TIMEOUT_SECONDS": str(SHUTDOWN_TIMEOUT_SECONDS),
        **(extra_environment or {}),
    }
    with log.open("wb") as output:
        return subprocess.Popen(  # noqa: S603 - the command is built in this file
            worker_command(markers), env=environment, stdout=output, stderr=subprocess.STDOUT
        )


def stop_worker(process: subprocess.Popen[bytes]) -> None:
    """Make sure a worker the test started is gone, whatever way the test ended."""
    if process.poll() is None:
        process.kill()
    process.wait()


def wait_until(
    condition: Callable[[], bool], what: str, log: Path, timeout: float = START_TIMEOUT_SECONDS
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    pytest.fail(f"{what} did not happen in time:\n{log.read_text()}")


def enqueue_with[Arguments: BaseModel](
    database: ClonedDatabase, task: TaskDefinition[Arguments], arguments: Arguments
) -> None:
    async def scenario() -> None:
        async with business_session(database) as session:
            await enqueue(session, task, arguments)
            await session.commit()

    asyncio.run(scenario())


def job_statuses(database: ClonedDatabase) -> dict[str, str]:
    # The queue's own periodic jobs carry no label: they are not the test's.
    rows = owner_query(
        database,
        "SELECT args->>'label', status::text FROM procrastinate_jobs"
        " WHERE args ? 'label' ORDER BY id",
    )
    return {str(label): str(status) for label, status in rows}
