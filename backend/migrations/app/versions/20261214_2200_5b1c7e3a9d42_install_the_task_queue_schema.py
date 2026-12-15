"""install the task queue schema

Procrastinate's schema for the pinned library version, run from the frozen file
`queue_sql/schema.sql`, copied unchanged from the library (ADR-0053). The migration history
alone rebuilds the queue, whatever library version is installed. The SQL is not the project's
to rewrite: this revision is left out of what Squawk checks (`FROZEN_SQL`, ADR-0075).

Revision ID: 5b1c7e3a9d42
Revises: accad2b8bbbd
Create Date: 2026-12-14 22:00:00.000000
"""

from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = "5b1c7e3a9d42"
down_revision: str | Sequence[str] | None = "accad2b8bbbd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# What the file is: the library's version and the original name of the script.
PROCRASTINATE_VERSION = "3.10.0"
FROZEN_SQL = "queue_sql/schema.sql"

QUEUE_TABLES = (
    "procrastinate_events",
    "procrastinate_periodic_defers",
    "procrastinate_jobs",
    "procrastinate_workers",
)
QUEUE_SEQUENCES = (
    "procrastinate_jobs_id_seq",
    "procrastinate_periodic_defers_id_seq",
    "procrastinate_events_id_seq",
)


def upgrade() -> None:
    sql = (Path(__file__).resolve().parent.parent / FROZEN_SQL).read_text(encoding="utf-8")
    # `sa.text` reads `:name` as a parameter: every colon of the file is escaped, so it is sent
    # as written. This also works when the SQL is only written out (`--sql`).
    op.execute(sa.text(sql.replace(":", "\\:")))
    # Rights are explicit (ADR-0081): the API enqueues and the worker runs jobs, both as the
    # application role. Its rights on the four tables, and on the sequences of their ids.
    role = _application_role()
    tables = ", ".join(QUEUE_TABLES)
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tables} TO {role}")  # noqa: S608
    op.execute(f"GRANT USAGE, SELECT ON SEQUENCE {', '.join(QUEUE_SEQUENCES)} TO {role}")  # noqa: S608


def downgrade() -> None:
    for table in QUEUE_TABLES:
        op.execute(f"DROP TABLE {table} CASCADE")
    # The functions have several signatures and none of them is named here: every function
    # whose name starts with `procrastinate_` goes, then the types.
    op.execute(
        sa.text(
            """
            DO $$
            DECLARE function_signature text;
            BEGIN
                FOR function_signature IN
                    SELECT oid::regprocedure::text FROM pg_proc
                    WHERE pronamespace = 'public'::regnamespace
                      AND proname LIKE 'procrastinate\\_%'
                LOOP
                    EXECUTE 'DROP FUNCTION ' || function_signature;
                END LOOP;
            END $$
            """
        )
    )
    op.execute("DROP TYPE procrastinate_job_to_defer_v1")
    op.execute("DROP TYPE procrastinate_job_event_type")
    op.execute("DROP TYPE procrastinate_job_status")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    # Quoted as an identifier: the name comes from configuration, not from this file.
    return op.get_context().dialect.identifier_preparer.quote(role)
