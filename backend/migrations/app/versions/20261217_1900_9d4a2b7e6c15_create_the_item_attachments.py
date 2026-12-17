"""create the item attachments

`item_attachments`: the link between an item and a file (ADR-0055). Both references carry the
organization (ADR-0044), so a file of another organization cannot be attached; a file is attached
to one item at most. The application role may read, insert and delete rows, never change one
(ADR-0081).

Revision ID: 9d4a2b7e6c15
Revises: 7b72710bfacd
Create Date: 2026-12-17 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9d4a2b7e6c15"
down_revision: str | Sequence[str] | None = "7b72710bfacd"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072), which the foreign key refers to.
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"


def upgrade() -> None:
    op.create_table(
        "item_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_item_attachments_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "item_id"],
            ["items.organization_id", "items.id"],
            name=op.f("fk_item_attachments_organization_id_item_id_items"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "file_id"],
            ["files.organization_id", "files.id"],
            name=op.f("fk_item_attachments_organization_id_file_id_files"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["accounts.id"], name=op.f("fk_item_attachments_created_by_accounts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_item_attachments")),
        sa.UniqueConstraint(
            "organization_id", "file_id", name=op.f("uq_item_attachments_organization_id_file_id")
        ),
    )
    op.create_index(
        op.f("ix_item_attachments_organization_id_item_id_created_at_id"),
        "item_attachments",
        ["organization_id", "item_id", "created_at", "id"],
    )
    op.create_index(op.f("ix_item_attachments_created_by"), "item_attachments", ["created_by"])
    op.execute(f"GRANT SELECT, INSERT, DELETE ON item_attachments TO {_application_role()}")


def downgrade() -> None:
    op.drop_table("item_attachments")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
