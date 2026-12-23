"""validate the link checks of the oidc exchanges

The revision that added linking to `oidc_exchanges` added these checks `NOT VALID`; validating
them scans the table without blocking writes (ADR-0075). The checks of `auth_tokens` are
validated by the previous revision.

Revision ID: d7f3b0a15e29
Revises: f1c8d05a7e46
Create Date: 2026-12-22 17:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d7f3b0a15e29"
down_revision: str | Sequence[str] | None = "f1c8d05a7e46"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKS = (
    "ck_oidc_exchanges_purpose_known",
    "ck_oidc_exchanges_session_matches_purpose",
)


def upgrade() -> None:
    for name in CHECKS:
        op.execute(f"ALTER TABLE oidc_exchanges VALIDATE CONSTRAINT {name}")


def downgrade() -> None:
    # A validated check stays valid: there is nothing to undo, the downgrade of the revision that
    # added the checks replaces them.
    pass
