"""index the items by title

The list of items can be ordered by title, then newest first (ADR-0061): the index serves that
order alone, since its directions are mixed. The table is new in this release and holds no row in
production yet, so the index is built in the transaction.

Revision ID: 5c1f9a3d7e24
Revises: 0e8b6c2f4d97
Create Date: 2026-12-16 21:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "5c1f9a3d7e24"
down_revision: str | Sequence[str] | None = "0e8b6c2f4d97"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX ix_items_organization_id_title_created_at_id"
        " ON items (organization_id, title, created_at DESC, id DESC)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX ix_items_organization_id_title_created_at_id")
