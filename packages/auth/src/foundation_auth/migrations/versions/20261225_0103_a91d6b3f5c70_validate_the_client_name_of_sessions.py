"""validate the client name of sessions

The check of `c4f7a2e8d913` was added `NOT VALID`, so it held for new rows only. This revision
validates it in a transaction of its own: the scan takes a lock that lets reads and writes go on
(ADR-0075).

Revision ID: a91d6b3f5c70
Revises: c4f7a2e8d913
Create Date: 2026-12-25 01:03:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a91d6b3f5c70"
down_revision: str | Sequence[str] | None = "c4f7a2e8d913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE sessions VALIDATE CONSTRAINT ck_sessions_client_name_length")


def downgrade() -> None:
    # A validated check stays valid: there is nothing to undo, the downgrade of the revision that
    # added the check drops it.
    pass
