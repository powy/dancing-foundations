"""The worker's entry point on a real process (ADR-0080 points 1, 2 and 7).

It refuses a database that is behind the code or is not this project's, and on `SIGTERM` it
stops fetching jobs, lets the running one finish, and exits. Only a real process receives the
signal the way a container does.
"""

import asyncio
import signal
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

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

START_TIMEOUT_SECONDS = 30.0
EXIT_TIMEOUT_SECONDS = 20.0
SHUTDOWN_TIMEOUT_SECONDS = 4


class LabelArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str


BUSY = TaskDefinition(name="tests.busy", arguments=LabelArguments)
CHAIN = TaskDefinition(name="tests.chain", arguments=LabelArguments)
ENDLESS = TaskDefinition(name="tests.endless", arguments=LabelArguments)


def worker_command(markers: Path) -> list[str]:
    entry = Path(__file__).parent.parent / "worker_entry.py"
    return [sys.executable, str(entry), str(markers)]


def start_worker(database: ClonedDatabase, markers: Path, log: Path) -> subprocess.Popen[bytes]:
    environment = {
        "APP_ENVIRONMENT": "test",
        "APP_DATABASE_URL": database.application_url,
        "APP_SHUTDOWN_TIMEOUT_SECONDS": str(SHUTDOWN_TIMEOUT_SECONDS),
    }
    with log.open("wb") as output:
        return subprocess.Popen(  # noqa: S603 - the command is built in this file
            worker_command(markers), env=environment, stdout=output, stderr=subprocess.STDOUT
        )


def wait_until(condition: Callable[[], bool], what: str, log: Path) -> None:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    pytest.fail(f"{what} did not happen in time:\n{log.read_text()}")


def enqueue_job(database: ClonedDatabase, task: TaskDefinition[LabelArguments], label: str) -> None:
    async def scenario() -> None:
        async with business_session(database) as session:
            await enqueue(session, task, LabelArguments(label=label))
            await session.commit()

    asyncio.run(scenario())


def job_statuses(database: ClonedDatabase) -> dict[str, str]:
    rows = owner_query(
        database, "SELECT args->>'label', status::text FROM procrastinate_jobs ORDER BY id"
    )
    return {str(label): str(status) for label, status in rows}


def run_to_the_end(
    database: ClonedDatabase, tmp_path: Path
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Start the worker on `database` and return its outcome, for a start that must fail."""
    log = tmp_path / "process.log"
    process = start_worker(database, tmp_path, log)
    try:
        exit_code = process.wait(EXIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        pytest.fail(f"the worker kept running on a database it must refuse:\n{log.read_text()}")
    return subprocess.CompletedProcess(process.args, exit_code), log.read_text()


def test_the_worker_refuses_a_database_that_is_behind_the_code(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    owner_query(cloned_database, "UPDATE alembic_version SET version_num = 'accad2b8bbbd'")

    outcome, log = run_to_the_end(cloned_database, tmp_path)

    assert outcome.returncode == 1
    assert "behind the code" in log
    assert "mise run migrate" in log


def test_the_worker_refuses_a_database_with_no_project_identity(
    empty_database: ClonedDatabase, tmp_path: Path
) -> None:
    outcome, log = run_to_the_end(empty_database, tmp_path)

    assert outcome.returncode == 1
    assert "not this project's database" in log


def test_the_worker_refuses_another_projects_database(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    owner_query(cloned_database, "UPDATE project_identity SET name = 'another'")

    outcome, log = run_to_the_end(cloned_database, tmp_path)

    assert outcome.returncode == 1
    assert "'another'" in log


def test_the_worker_takes_the_committed_job_then_lets_it_finish_on_sigterm(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    log = tmp_path / "process.log"
    process = start_worker(cloned_database, tmp_path, log)
    try:
        enqueue_job(cloned_database, BUSY, "first")
        wait_until(lambda: (tmp_path / "first.started").exists(), "the job starting", log)
        process.send_signal(signal.SIGTERM)
        # A job committed after the signal is not fetched: the worker has stopped fetching.
        time.sleep(0.3)
        enqueue_job(cloned_database, BUSY, "second")
        exit_code = process.wait(EXIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        pytest.fail(f"the worker did not stop after SIGTERM:\n{log.read_text()}")
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()

    assert exit_code == 0, log.read_text()
    assert (tmp_path / "first.finished").exists()
    assert not (tmp_path / "second.started").exists()
    assert job_statuses(cloned_database) == {"first": "succeeded", "second": "todo"}


def test_a_job_can_defer_another_job_on_the_workers_pool(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    log = tmp_path / "process.log"
    process = start_worker(cloned_database, tmp_path, log)
    try:
        enqueue_job(cloned_database, CHAIN, "first")
        wait_until(lambda: (tmp_path / "first-next.finished").exists(), "the second job", log)
        process.send_signal(signal.SIGTERM)
        process.wait(EXIT_TIMEOUT_SECONDS)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()

    assert job_statuses(cloned_database) == {"first": "succeeded", "first-next": "succeeded"}


def test_a_job_that_outlasts_the_shutdown_timeout_is_asked_to_stop(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    log = tmp_path / "process.log"
    process = start_worker(cloned_database, tmp_path, log)
    try:
        enqueue_job(cloned_database, ENDLESS, "endless")
        wait_until(lambda: (tmp_path / "endless.started").exists(), "the job starting", log)
        signal_sent_at = time.monotonic()
        process.send_signal(signal.SIGTERM)
        exit_code = process.wait(EXIT_TIMEOUT_SECONDS)
        stopped_after = time.monotonic() - signal_sent_at
    except subprocess.TimeoutExpired:
        pytest.fail(f"the worker did not stop after SIGTERM:\n{log.read_text()}")
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()

    assert exit_code == 0, log.read_text()
    # It waited for the job, then stopped: not at once, and not long after the timeout.
    assert SHUTDOWN_TIMEOUT_SECONDS - 0.5 <= stopped_after < SHUTDOWN_TIMEOUT_SECONDS + 5
    # Without a retry strategy the library ends the job as aborted (ADR-0211, Consequences).
    assert job_statuses(cloned_database)["endless"] == "aborted"


def test_the_worker_has_no_database_url_and_says_so() -> None:
    result = subprocess.run(  # noqa: S603 - the command is built in this file
        [sys.executable, "-m", "app.worker"],
        env={"APP_ENVIRONMENT": "test"},
        capture_output=True,
        text=True,
        timeout=EXIT_TIMEOUT_SECONDS,
        check=False,
    )

    assert result.returncode == 1
    assert "APP_DATABASE_URL is not set" in result.stdout + result.stderr
