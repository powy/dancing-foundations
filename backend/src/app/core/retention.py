"""The retention registry: how long each table keeps its rows, or why it keeps them for good.

ADR-0079 asks that every table of the schema be declared, either with a delay and the
condition that allows its purge, or as permanent with its lifecycle stated. A test lists the
tables of the migrated database and fails on one that is not here, and on an entry that names
no table. A change that adds a table adds its entry in the same commit.

This module only describes. The purge of each category is a batch task of its own, and expiry
is checked when the data is read, whatever the purge does (ADR-0079, point 2).
"""

from dataclasses import dataclass

# The default delay of finished jobs (ADR-0079): a project that keeps them longer changes it here.
FINISHED_JOBS_RETENTION_DAYS = 30
# What an email was, to whom, when and with what result (its content is cleared at sending): ADR-0041.
EMAIL_OUTBOX_RETENTION_DAYS = 30


@dataclass(frozen=True)
class Delay:
    """Rows are purged `days` after `starts_at`, only when `purge_condition` holds."""

    days: int
    starts_at: str
    purge_condition: str
    origin: str


@dataclass(frozen=True)
class Permanent:
    """Rows are kept for the stated lifecycle, which is not a delay."""

    lifecycle: str
    origin: str


Retention = Delay | Permanent

_QUEUE_ROWS_FOLLOW_THEIR_JOB = Permanent(
    lifecycle="Deleted with the finished job they describe, after its delay",
    origin="ADR-0053, ADR-0079",
)

# Every table of the schemas the project manages, by name.
RETENTION_REGISTRY: dict[str, Retention] = {
    "alembic_version": Permanent(
        lifecycle="One row per series, for the life of the database: the migrations' own record",
        origin="ADR-0011",
    ),
    "project_identity": Permanent(
        lifecycle="One row, for the life of the database: the name the start-up check reads",
        origin="ADR-0080",
    ),
    "email_outbox": Delay(
        days=EMAIL_OUTBOX_RETENTION_DAYS,
        starts_at="End of sending (sent or failed)",
        purge_condition="The row is sent or failed; a queued row is never purged",
        origin="ADR-0041, ADR-0079",
    ),
    "procrastinate_jobs": Delay(
        days=FINISHED_JOBS_RETENTION_DAYS,
        starts_at="End of execution",
        purge_condition=(
            "Succeeded, canceled, aborted, or failed after the last attempt; "
            "never a job still waiting, running or retryable"
        ),
        origin="ADR-0053, ADR-0079",
    ),
    "procrastinate_events": _QUEUE_ROWS_FOLLOW_THEIR_JOB,
    "procrastinate_periodic_defers": Permanent(
        lifecycle="The last tick of each periodic task: the library deletes the older ones itself",
        origin="ADR-0053",
    ),
    "procrastinate_workers": Permanent(
        lifecycle="One row per running worker; a starting worker removes those whose heartbeat stopped",
        origin="ADR-0080",
    ),
}


def undeclared_tables(present: set[str]) -> set[str]:
    """Return the tables that exist in the database and have no entry."""
    return present - RETENTION_REGISTRY.keys()


def unknown_entries(present: set[str]) -> set[str]:
    """Return the entries that name no table of the database."""
    return RETENTION_REGISTRY.keys() - present
