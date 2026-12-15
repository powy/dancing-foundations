"""The worker with two registered tasks, started as the production entry point does.

The worker tests run this file as a real process (ADR-0080, point 7). It registers a task that
stays busy for a while and one that never ends by itself, then calls `app.worker.main`. Each
task writes a marker file in the folder given as the argument, so the test sees when a job
started and finished.
"""

import asyncio
import sys
from pathlib import Path

from app.platform.tasks.queue import app
from app.worker import main

MARKERS = Path(sys.argv[1])

# Longer than the time the test waits before it sends the stop signal, shorter than its timeout.
BUSY_SECONDS = 2.0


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


if __name__ == "__main__":
    main()
