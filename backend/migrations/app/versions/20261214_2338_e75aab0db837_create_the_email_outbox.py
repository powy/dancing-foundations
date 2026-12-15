"""create the email outbox

The table every email passes through (ADR-0041): written in the transaction that asks for the
email, read and ended by the sending task. The checks keep the content out of a final row.

Revision ID: e75aab0db837
Revises: 5b1c7e3a9d42
Create Date: 2026-12-14 23:38:33.396884
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e75aab0db837"
down_revision: str | Sequence[str] | None = "5b1c7e3a9d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "email_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("recipient", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("text_body", sa.Text(), nullable=True),
        sa.Column("html_body", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'queued'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'queued') = (finished_at IS NULL)",
            name=op.f("ck_email_outbox_finished_when_final"),
        ),
        sa.CheckConstraint(
            "status = 'queued' OR (subject IS NULL AND text_body IS NULL AND html_body IS NULL)",
            name=op.f("ck_email_outbox_final_row_has_no_content"),
        ),
        sa.CheckConstraint(
            "status <> 'queued' OR (subject IS NOT NULL AND text_body IS NOT NULL)",
            name=op.f("ck_email_outbox_queued_row_has_content"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'sent', 'failed')", name=op.f("ck_email_outbox_status_known")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_outbox")),
    )
    # Rights are explicit (ADR-0081): rows are written and ended, never deleted until the
    # purge of the retention delay (ADR-0079) is built and asks for it.
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON email_outbox TO {_application_role()}")


def downgrade() -> None:
    op.drop_table("email_outbox")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
