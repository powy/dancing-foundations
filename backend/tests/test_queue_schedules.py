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
from app.platform.tasks import operations, purges
from app.platform.tasks.queue import app
from app.workflows import account_deletion, inactive_accounts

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
ACCOUNT_TASKS = (
    account_deletion.RESUME_DELETIONS,
    inactive_accounts.WARN_INACTIVE_ACCOUNTS,
    inactive_accounts.DELETE_INACTIVE_ACCOUNTS,
)
PURGE_TASKS = (
    purges.PURGE_EMAIL_OUTBOX,
    purges.PURGE_INVITATIONS,
    purges.PURGE_EXPIRED_SESSIONS,
    purges.PURGE_EXPIRED_AUTH_TOKENS,
    purges.PURGE_AUTH_EVENTS,
    purges.PURGE_AUDIT_EVENTS,
    purges.PURGE_WEBHOOK_EVENTS,
    purges.PURGE_STALE_DELIVERABILITY_MARKS,
    purges.PURGE_OPERATOR_SESSIONS,
    purges.PURGE_OPERATOR_INVITATIONS,
    purges.PURGE_OPERATOR_PENDING_SIGN_INS,
)
# The task that purges each table the registry declares with a delay (ADR-0079, point 3).
PURGE_OF_TABLE = {
    "procrastinate_jobs": operations.REMOVE_FINISHED_JOBS,
    "rate_limit_counters": operations.PURGE_RATE_LIMIT_COUNTERS,
    "oidc_exchanges": operations.PURGE_OIDC_EXCHANGES,
    "idempotency_keys": operations.PURGE_IDEMPOTENCY_KEYS,
    "email_outbox": purges.PURGE_EMAIL_OUTBOX,
    "invitations": purges.PURGE_INVITATIONS,
    "sessions": purges.PURGE_EXPIRED_SESSIONS,
    "auth_tokens": purges.PURGE_EXPIRED_AUTH_TOKENS,
    "auth_events": purges.PURGE_AUTH_EVENTS,
    "audit_events": purges.PURGE_AUDIT_EVENTS,
    "webhook_events": purges.PURGE_WEBHOOK_EVENTS,
    "operator_sessions": purges.PURGE_OPERATOR_SESSIONS,
    "operator_invitations": purges.PURGE_OPERATOR_INVITATIONS,
    "operator_pending_sign_ins": purges.PURGE_OPERATOR_PENDING_SIGN_INS,
}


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

    assert result.stdout.strip() == str(sorted(UPKEEP_TASKS + PURGE_TASKS))


def test_the_worker_registers_the_task_that_processes_the_webhook_events() -> None:
    # A fresh process: only what the worker itself imports counts, not this file's imports.
    code = (
        "from app import worker; from app.platform.tasks.queue import app;"
        " print('platform.webhooks.process_event' in app.tasks)"
    )
    result = subprocess.run(  # noqa: S603 - the command is built in this file
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "True"


def test_each_periodic_task_has_a_queueing_lock_and_a_valid_schedule() -> None:
    assert set(periodic_tasks()) == (
        set(UPKEEP_TASKS) | set(FILE_TASKS) | set(ACCOUNT_TASKS) | set(PURGE_TASKS)
    )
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


def test_every_table_the_registry_purges_after_a_delay_has_its_scheduled_task() -> None:
    delayed = {table for table, entry in RETENTION_REGISTRY.items() if isinstance(entry, Delay)}

    # A table declared with a delay and no task here is a purge nobody runs.
    assert delayed == set(PURGE_OF_TABLE)
    for table, task in PURGE_OF_TABLE.items():
        assert task in periodic_tasks(), table
        assert f"`{task}`" in str(RETENTION_REGISTRY[table]) or table in {
            "procrastinate_jobs",
            "rate_limit_counters",
            "oidc_exchanges",
            "idempotency_keys",
        }, table


def test_the_registry_names_the_task_that_removes_the_marks_of_former_addresses() -> None:
    entry = RETENTION_REGISTRY["email_deliverability"]

    assert isinstance(entry, Permanent)
    assert f"`{purges.PURGE_STALE_DELIVERABILITY_MARKS}`" in entry.lifecycle


def test_the_registry_names_the_tasks_that_warn_and_delete_the_inactive_accounts() -> None:
    entry = RETENTION_REGISTRY["accounts"]

    assert isinstance(entry, Permanent)
    assert f"`{inactive_accounts.WARN_INACTIVE_ACCOUNTS}`" in entry.lifecycle
    assert f"`{inactive_accounts.DELETE_INACTIVE_ACCOUNTS}`" in entry.lifecycle
