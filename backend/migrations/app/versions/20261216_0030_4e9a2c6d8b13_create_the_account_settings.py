"""create the account settings

The settings of an account, one row each (ADR-0016): a version for the optimistic locking of
ADR-0067 and one JSONB document the application validates. A row is written by the first change;
an account with none reads the defaults. The table refers to the package's `accounts`, so the
revision runs after the package's.

Revision ID: 4e9a2c6d8b13
Revises: 3d8f1b6c4a75
Create Date: 2026-12-16 00:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "4e9a2c6d8b13"
down_revision: str | Sequence[str] | None = "3d8f1b6c4a75"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072).
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"


def upgrade() -> None:
    op.create_table(
        "account_settings",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_account_settings_version_positive")),
        sa.CheckConstraint(
            "jsonb_typeof(document) = 'object'",
            name=op.f("ck_account_settings_document_is_an_object"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_account_settings_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("account_id", name=op.f("pk_account_settings")),
    )
    # Rights are explicit (ADR-0081): a row is written, read and changed, never deleted here.
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON account_settings TO {_application_role()}")


def downgrade() -> None:
    op.drop_table("account_settings")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
