"""index the items by title

The list of items can be ordered by title, then newest first (ADR-0061): the index serves that
order alone, since its directions are mixed. It is built `CONCURRENTLY`, in a revision of its own
that can be replayed (ADR-0075): `IF NOT EXISTS` lets a run that stopped halfway start again, and
an index left invalid by it is dropped and built again.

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

INDEX = "ix_items_organization_id_title_created_at_id"


def upgrade() -> None:
    # `CONCURRENTLY` cannot run in a transaction.
    with op.get_context().autocommit_block():
        # The build of a large table outlasts the connection's 60 s limit; `SET LOCAL` would do
        # nothing outside a transaction, so the limit is set for the session and reset after.
        op.execute("SET statement_timeout = '30min'")
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDEX}")
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {INDEX}"
            " ON items (organization_id, title, created_at DESC, id DESC)"
        )
        op.execute("RESET statement_timeout")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDEX}")
