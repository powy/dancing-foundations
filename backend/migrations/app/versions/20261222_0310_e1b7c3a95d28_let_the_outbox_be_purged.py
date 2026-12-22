"""let the application delete the finished rows of the email outbox

The purge of the outbox (ADR-0079) removes the rows sent or failed 30 days ago: the application
role may now delete from `email_outbox`. A row still queued is never deleted by the purge, whose
statement says so; the right is the table's, since a column-level `DELETE` does not exist.

Revision ID: e1b7c3a95d28
Revises: a4c8e1f6b039
Create Date: 2026-12-22 03:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e1b7c3a95d28"
down_revision: str | Sequence[str] | None = "a4c8e1f6b039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON email_outbox TO {_application_role()}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON email_outbox FROM {_application_role()}")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
