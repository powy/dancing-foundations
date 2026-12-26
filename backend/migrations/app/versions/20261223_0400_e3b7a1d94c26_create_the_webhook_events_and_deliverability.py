"""create the webhook events and the email deliverability

`webhook_events`: the events a provider sent, one row each, unique per provider and the sender's
delivery identifier (ADR-0066); the raw content is kept for a limited time (ADR-0079). The application
role may read, insert and delete rows and write only the instant of processing (ADR-0081): what was
received is never changed.

`email_deliverability`: the mark of an address the provider could not deliver to, one row per
account (ADR-0041). The application role may read, write and delete it.

Revision ID: e3b7a1d94c26
Revises: c3e9a7d5b160
Create Date: 2026-12-23 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e3b7a1d94c26"
down_revision: str | Sequence[str] | None = "c3e9a7d5b160"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072), which the foreign key refers to.
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"


def upgrade() -> None:
    op.create_table(
        "webhook_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("delivery_id", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_webhook_events")),
        sa.UniqueConstraint(
            "provider", "delivery_id", name=op.f("uq_webhook_events_provider_delivery_id")
        ),
    )
    op.create_table(
        "email_deliverability",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("marked_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "reason IN ('bounced', 'complained', 'suppressed')",
            name=op.f("ck_email_deliverability_reason_known"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_email_deliverability_account_id_accounts"),
        ),
        sa.PrimaryKeyConstraint("account_id", name=op.f("pk_email_deliverability")),
    )
    role = _application_role()
    op.execute(f"GRANT SELECT, INSERT, DELETE ON webhook_events TO {role}")
    op.execute(f"GRANT UPDATE (processed_at) ON webhook_events TO {role}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON email_deliverability TO {role}")


def downgrade() -> None:
    op.drop_table("email_deliverability")
    op.drop_table("webhook_events")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
