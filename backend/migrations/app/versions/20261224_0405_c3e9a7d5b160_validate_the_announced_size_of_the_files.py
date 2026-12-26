"""validate the check of the announced size of the files

The revision that added the column added its check `NOT VALID`; validating it scans the table
without blocking writes (ADR-0075).

Revision ID: c3e9a7d5b160
Revises: b8d2f6a13c47
Create Date: 2026-12-24 04:05:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c3e9a7d5b160"
down_revision: str | Sequence[str] | None = "b8d2f6a13c47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE files VALIDATE CONSTRAINT ck_files_announced_size_not_negative")


def downgrade() -> None:
    # A validated check stays valid: the downgrade of the revision that added it drops it.
    pass
