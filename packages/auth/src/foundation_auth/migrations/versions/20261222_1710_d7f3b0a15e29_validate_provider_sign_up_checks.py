"""validate the checks of provider sign-up and linking

The previous revision added these checks `NOT VALID`; validating them scans the tables without
blocking writes (ADR-0075).

Revision ID: d7f3b0a15e29
Revises: c5e2a9d47b18
Create Date: 2026-12-22 17:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d7f3b0a15e29"
down_revision: str | Sequence[str] | None = "c5e2a9d47b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKS = (
    ("auth_tokens", "ck_auth_tokens_purpose_known"),
    ("auth_tokens", "ck_auth_tokens_account_unless_sign_up"),
    ("auth_tokens", "ck_auth_tokens_provider_matches_purpose"),
    ("auth_tokens", "ck_auth_tokens_browser_hash_is_32_bytes"),
    ("oidc_exchanges", "ck_oidc_exchanges_purpose_known"),
    ("oidc_exchanges", "ck_oidc_exchanges_session_matches_purpose"),
)


def upgrade() -> None:
    for table, name in CHECKS:
        op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")


def downgrade() -> None:
    # A validated check stays valid: there is nothing to undo, the previous revision's downgrade
    # replaces the checks.
    pass
