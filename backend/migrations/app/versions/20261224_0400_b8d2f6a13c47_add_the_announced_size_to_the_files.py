"""add the announced size to the files

An organization's stored files are limited in bytes, and an upload still `pending` counts for the
size it announced (ADR-0055): its real size is not known before it is stored. The column is empty
for a file no upload announced (a data export) and for the uploads announced before it existed,
which count for nothing until they are published, when the real size is checked.

The check is added `NOT VALID`, which takes no long lock; the next revision validates it
(ADR-0075). The application role inserts the column and never updates it (ADR-0081).

Revision ID: b8d2f6a13c47
Revises: e1b7c3a95d28
Create Date: 2026-12-24 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d2f6a13c47"
down_revision: str | Sequence[str] | None = "e1b7c3a95d28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("files", sa.Column("announced_size_bytes", sa.BigInteger(), nullable=True))
    op.execute(
        "ALTER TABLE files ADD CONSTRAINT ck_files_announced_size_not_negative"
        " CHECK (announced_size_bytes IS NULL OR announced_size_bytes >= 0) NOT VALID"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_files_announced_size_not_negative"), "files", type_="check")
    op.drop_column("files", "announced_size_bytes")
