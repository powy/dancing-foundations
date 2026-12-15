"""The worker with two registered tasks, started as the production entry point does.

The worker tests run this file as a real process (ADR-0080, point 7). It registers a task that
stays busy for a while and one that never ends by itself, then calls `app.worker.main`. Each
task writes a marker file in the folder given as the argument, so the test sees when a job
started and finished.
"""

import asyncio
import sys
from pathlib import Path

from procrastinate import JobContext

from app.core.retention import FINISHED_JOBS_RETENTION_DAYS
from app.platform.tasks.operations import HOURS_PER_DAY, remove_finished, retry_stalled
from app.platform.tasks.queue import app
from app.worker import main

MARKERS = Path(sys.argv[1])

# Longer than the time the test waits before it sends the stop signal, shorter than its timeout.
BUSY_SECONDS = 2.0
EXTERNAL_CALL_SECONDS = 1.5
STALLED_AFTER_TEST = 5.0


@app.task(name="tests.busy")
async def busy(label: str) -> None:
    (MARKERS / f"{label}.started").touch()
    await asyncio.sleep(BUSY_SECONDS)
    (MARKERS / f"{label}.finished").touch()


@app.task(name="tests.chain")
async def chain(label: str) -> None:
    # A job that defers another: it needs the worker's open pool on the task's own app.
    await busy.defer_async(label=f"{label}-next")


@app.task(name="tests.endless")
async def endless(label: str) -> None:
    (MARKERS / f"{label}.started").touch()
    await asyncio.sleep(3600)


@app.task(name="tests.hang_first_time")
async def hang_first_time(label: str) -> None:
    # The first run never ends by itself (its worker is killed); a retry finishes at once.
    if (MARKERS / f"{label}.started").exists():
        (MARKERS / f"{label}.finished").touch()
        return
    (MARKERS / f"{label}.started").touch()
    await asyncio.sleep(3600)


@app.task(name="tests.external_call")
async def external_call(label: str) -> None:
    # Stands for a call to a service: the job waits here, away from the database.
    (MARKERS / f"{label}.started").touch()
    await asyncio.sleep(EXTERNAL_CALL_SECONDS)
    (MARKERS / f"{label}.finished").touch()


@app.task(name="tests.retry_stalled_now", pass_context=True)
async def retry_stalled_now(context: JobContext, label: str) -> None:
    # The upkeep's own function with a short delay, since the registered task waits 30 s.
    await retry_stalled(context.app.job_manager, seconds_since_heartbeat=STALLED_AFTER_TEST)


@app.task(name="tests.remove_finished_now", pass_context=True)
async def remove_finished_now(context: JobContext, label: str) -> None:
    await remove_finished(
        context.app.job_manager, retention_hours=FINISHED_JOBS_RETENTION_DAYS * HOURS_PER_DAY
    )


if __name__ == "__main__":
    main()
