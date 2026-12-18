"""create the items

`items`: the example entity (C03), owned by an organization (ADR-0044). It refers to its
organization and to the account that created it. The application role may read and write rows
and delete them, the deletion of an item and of its organization being the application's own
steps, never a cascade of the database (ADR-0044, ADR-0081). It may not change a row yet: the
edit comes with its own revision.

Revision ID: 0e8b6c2f4d97
Revises: 9d7a5b1c3e86
Create Date: 2026-12-16 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0e8b6c2f4d97"
down_revision: str | Sequence[str] | None = "9d7a5b1c3e86"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072), which the foreign key refers to.
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"


def upgrade() -> None:
    op.create_table(
        "items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(title) BETWEEN 1 AND 200", name=op.f("ck_items_title_length")
        ),
        sa.CheckConstraint(
            "description IS NULL OR char_length(description) <= 5000",
            name=op.f("ck_items_description_length"),
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_items_version_positive")),
        sa.ForeignKeyConstraint(
            ["created_by"], ["accounts.id"], name=op.f("fk_items_created_by_accounts")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_items_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
        sa.UniqueConstraint("organization_id", "id", name=op.f("uq_items_organization_id_id")),
    )
    op.create_index(
        op.f("ix_items_organization_id_created_at_id"),
        "items",
        ["organization_id", "created_at", "id"],
    )
    op.create_index(op.f("ix_items_created_by"), "items", ["created_by"])
    op.execute(f"GRANT SELECT, INSERT, DELETE ON items TO {_application_role()}")


def downgrade() -> None:
    op.drop_table("items")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
