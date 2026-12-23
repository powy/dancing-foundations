"""The queue's upkeep tasks and the retention registry, without a database (ADR-0079, ADR-0080)."""

import inspect
import subprocess
import sys

from procrastinate.worker import Worker

from app.core.retention import (
    FINISHED_JOBS_RETENTION_DAYS,
    RETENTION_REGISTRY,
    Delay,
    Permanent,
    undeclared_tables,
    unknown_entries,
)
from app.platform.files import tasks as file_tasks
from app.platform.tasks import operations
from app.platform.tasks.queue import app
from app.workflows import account_deletion

UPKEEP_TASKS = (
    operations.RETRY_STALLED_JOBS,
    operations.REMOVE_FINISHED_JOBS,
    operations.PURGE_RATE_LIMIT_COUNTERS,
    operations.PURGE_OIDC_EXCHANGES,
    operations.PURGE_IDEMPOTENCY_KEYS,
)
FILE_TASKS = (
    file_tasks.CLEANUP_STALE_UPLOADS,
    file_tasks.DELETE_MARKED_FILES,
    file_tasks.RECONCILE_STORAGE,
    file_tasks.EXPIRE_EXPORTS,
)
ACCOUNT_TASKS = (account_deletion.RESUME_DELETIONS,)


def periodic_tasks() -> dict[str, tuple[str, str | None]]:
    """The periodic tasks of the queue's app: name → (schedule, queueing lock)."""
    return {
        periodic.task.name: (periodic.cron, periodic.task.queueing_lock)
        for periodic in app.periodic_registry.periodic_tasks.values()
    }


def next_run_after_epoch(cron: str) -> float:
    """The first tick of `cron` after time 0, read by the library's own scheduler."""
    (periodic,) = (
        periodic
        for periodic in app.periodic_registry.periodic_tasks.values()
        if periodic.cron == cron
    )
    return float(periodic.croniter.get_next(float, 0))


def test_the_task_interface_alone_registers_the_upkeep_tasks() -> None:
    # A fresh process that imports the interface, as the worker's entry point does.
    code = (
        "from app.platform.tasks import api; from app.platform.tasks.queue import app;"
        " print(sorted(p.task.name for p in app.periodic_registry.periodic_tasks.values()))"
    )
    result = subprocess.run(  # noqa: S603 - the command is built in this file
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == str(sorted(UPKEEP_TASKS))


def test_each_periodic_task_has_a_queueing_lock_and_a_valid_schedule() -> None:
    assert set(periodic_tasks()) == set(UPKEEP_TASKS) | set(FILE_TASKS) | set(ACCOUNT_TASKS)
    for name, (cron, queueing_lock) in periodic_tasks().items():
        assert next_run_after_epoch(cron) > 0, name
        # A slow run is never doubled: no second job is queued while one is pending.
        assert queueing_lock == name


def test_the_stalled_job_retry_runs_every_minute() -> None:
    assert next_run_after_epoch(operations.RETRY_STALLED_CRON) == 60


def test_the_defaults_of_the_registered_tasks_are_the_documented_ones() -> None:
    stalled = inspect.signature(operations.retry_stalled_jobs.func).parameters
    removal = inspect.signature(operations.remove_finished_jobs.func).parameters
    worker = inspect.signature(Worker.__init__).parameters

    # A worker is stalled after the time at which the library prunes it.
    assert stalled["seconds_since_heartbeat"].default == worker["stalled_worker_timeout"].default
    assert removal["retention_hours"].default == 30 * 24


def test_finished_jobs_are_kept_thirty_days_by_default() -> None:
    entry = RETENTION_REGISTRY["procrastinate_jobs"]

    assert isinstance(entry, Delay)
    assert entry.days == FINISHED_JOBS_RETENTION_DAYS == 30
    assert "never a job still waiting" in entry.purge_condition


def test_every_entry_of_the_registry_says_where_it_comes_from_and_is_valid() -> None:
    for table, entry in RETENTION_REGISTRY.items():
        assert entry.origin, table
        match entry:
            case Delay():
                assert entry.days > 0, table
                assert entry.starts_at, table
                assert entry.purge_condition, table
            case Permanent():
                assert entry.lifecycle, table


def test_the_comparison_names_a_forgotten_table_and_a_stale_entry() -> None:
    declared = set(RETENTION_REGISTRY)

    assert undeclared_tables(declared | {"invoices"}) == {"invoices"}
    assert unknown_entries(declared - {"project_identity"}) == {"project_identity"}
    assert undeclared_tables(declared) == set()
    assert unknown_entries(declared) == set()
