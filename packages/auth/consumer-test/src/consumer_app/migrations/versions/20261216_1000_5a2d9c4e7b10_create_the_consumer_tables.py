"""create the consumer tables

`organizations`, whose `account_id` is a foreign key to the package's `accounts`, and `outbox`,
where the email port writes. The revision depends on the package's revision that creates
`accounts` (ADR-0011, ADR-0072), so the order holds whatever the sequence of upgrades.

Revision ID: 5a2d9c4e7b10
Revises:
Create Date: 2026-12-16 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5a2d9c4e7b10"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("consumer",)
# The package's revision that creates `accounts`.
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_organizations"),
        sa.UniqueConstraint("account_id", name="uq_organizations_account_id"),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name="fk_organizations_account_id_accounts"
        ),
    )
    op.create_table(
        "outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("recipient", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("token", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_outbox"),
    )
    # `env.py` hands the application role's name over, as the package's revisions expect.
    configuration = op.get_context().config
    if configuration is None or configuration.attributes.get("application_role") is None:
        raise RuntimeError("the application role is not set: rights go to that role")
    quoted = op.get_context().dialect.identifier_preparer.quote(
        configuration.attributes["application_role"]
    )
    op.execute(f"GRANT SELECT, INSERT ON organizations TO {quoted}")
    op.execute(f"GRANT INSERT ON outbox TO {quoted}")


def downgrade() -> None:
    op.drop_table("outbox")
    op.drop_table("organizations")
