"""add the client name to sessions

A bearer session records the client it was issued to, the platform and device model the
application sends at sign-in (ADR-0107, contract point 9; MOB-R28), so a list of open sessions can
say which device each belongs to. No device identifier is stored. The column is empty for a cookie
session and for every session made before this revision.

The check on its length is added `NOT VALID` here, which takes no long lock; the next revision
validates it (ADR-0075, one sensitive operation per revision). The table's rights do not change
(ADR-0081).

Revision ID: c4f7a2e8d913
Revises: b8d2f64c0e17
Create Date: 2026-12-25 01:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4f7a2e8d913"
down_revision: str | Sequence[str] | None = "b8d2f64c0e17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("client_name", sa.Text(), nullable=True))
    op.execute(
        "ALTER TABLE sessions ADD CONSTRAINT ck_sessions_client_name_length CHECK "
        "(client_name IS NULL OR char_length(client_name) BETWEEN 1 AND 100) NOT VALID"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP CONSTRAINT ck_sessions_client_name_length")
    op.drop_column("sessions", "client_name")
