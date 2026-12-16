"""record the terms acceptances

The terms of use an account accepted, one row per account and version (C09): the version and the
date, kept as a history because the data export lists it (C08). The application owns this table
(ADR-0072); it refers to the package's `accounts`, so the revision runs after the package's.

Revision ID: 9c2e5b7a1d34
Revises: e75aab0db837
Create Date: 2026-12-15 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c2e5b7a1d34"
down_revision: str | Sequence[str] | None = "e75aab0db837"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072).
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"


def upgrade() -> None:
    op.create_table(
        "terms_acceptances",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column(
            "accepted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("version <> ''", name=op.f("ck_terms_acceptances_version_not_empty")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_terms_acceptances_account_id_accounts"),
        ),
        sa.PrimaryKeyConstraint("account_id", "version", name=op.f("pk_terms_acceptances")),
    )
    # Rights are explicit (ADR-0081): an acceptance is written and read, never changed.
    op.execute(f"GRANT SELECT, INSERT ON terms_acceptances TO {_application_role()}")


def downgrade() -> None:
    op.drop_table("terms_acceptances")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
