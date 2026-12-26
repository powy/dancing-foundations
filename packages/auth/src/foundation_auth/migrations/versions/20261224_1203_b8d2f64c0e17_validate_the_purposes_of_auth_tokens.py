"""validate the purposes of the auth tokens

The previous revision added this check `NOT VALID`; validating it scans the table without
blocking writes (ADR-0075).

Revision ID: b8d2f64c0e17
Revises: a3c7e91b5d24
Create Date: 2026-12-24 12:03:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b8d2f64c0e17"
down_revision: str | Sequence[str] | None = "a3c7e91b5d24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE auth_tokens VALIDATE CONSTRAINT ck_auth_tokens_purpose_known")


def downgrade() -> None:
    # A validated check stays valid: there is nothing to undo, the downgrade of the revision that
    # added the check replaces it.
    pass
