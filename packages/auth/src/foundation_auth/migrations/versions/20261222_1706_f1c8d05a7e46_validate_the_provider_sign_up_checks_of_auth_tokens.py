"""validate the provider sign-up checks of the auth tokens

The revision that added provider sign-up to `auth_tokens` added these checks `NOT VALID`;
validating them scans the table without blocking writes (ADR-0075). `oidc_exchanges` has the
next revision to itself.

Revision ID: f1c8d05a7e46
Revises: e9a4c61f3b72
Create Date: 2026-12-22 17:06:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f1c8d05a7e46"
down_revision: str | Sequence[str] | None = "e9a4c61f3b72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKS = (
    "ck_auth_tokens_purpose_known",
    "ck_auth_tokens_account_unless_sign_up",
    "ck_auth_tokens_provider_matches_purpose",
    "ck_auth_tokens_browser_hash_is_32_bytes",
)


def upgrade() -> None:
    for name in CHECKS:
        op.execute(f"ALTER TABLE auth_tokens VALIDATE CONSTRAINT {name}")


def downgrade() -> None:
    # A validated check stays valid: there is nothing to undo, the downgrade of the revision that
    # added the checks replaces them.
    pass
