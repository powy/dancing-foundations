"""add provider sign-up and linking

Two additions for a person who comes through an external provider (ADR-0070, points 2 and 4):

- `auth_tokens` gets the purpose `oidc_sign_up`: the pending sign-up of an unknown sign-in method.
  It holds the provider's `issuer` and the person's `subject` beside the address the link was sent
  to, and no account: nothing exists before our own link has verified the address. The two new
  columns are empty for every other purpose, and the database checks it.
- `oidc_exchanges` gets the purpose `link`: the explicit linking of a provider to the account of a
  signed-in session, which, like a re-authentication, names the session it starts from.

The rights of both tables do not change (ADR-0081). The rows are small and few: the constraints
are checked while the table is locked for a moment.

Revision ID: c5e2a9d47b18
Revises: b6d1e8f20a37
Create Date: 2026-12-22 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5e2a9d47b18"
down_revision: str | Sequence[str] | None = "b6d1e8f20a37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("auth_tokens", sa.Column("issuer", sa.Text(), nullable=True))
    op.add_column("auth_tokens", sa.Column("subject", sa.Text(), nullable=True))
    op.drop_constraint(op.f("ck_auth_tokens_purpose_known"), "auth_tokens", type_="check")
    op.create_check_constraint(
        op.f("ck_auth_tokens_purpose_known"),
        "auth_tokens",
        "purpose IN ('sign_up', 'oidc_sign_up', 'email_change', 'password_reset')",
    )
    op.drop_constraint(op.f("ck_auth_tokens_account_unless_sign_up"), "auth_tokens", type_="check")
    op.create_check_constraint(
        op.f("ck_auth_tokens_account_unless_sign_up"),
        "auth_tokens",
        "(purpose IN ('sign_up', 'oidc_sign_up')) = (account_id IS NULL)",
    )
    # A pending provider sign-up names its sign-in method; no other purpose does.
    op.create_check_constraint(
        op.f("ck_auth_tokens_provider_matches_purpose"),
        "auth_tokens",
        "(purpose = 'oidc_sign_up') = (issuer IS NOT NULL AND subject IS NOT NULL) "
        "AND (issuer IS NULL) = (subject IS NULL)",
    )

    op.drop_constraint(op.f("ck_oidc_exchanges_purpose_known"), "oidc_exchanges", type_="check")
    op.create_check_constraint(
        op.f("ck_oidc_exchanges_purpose_known"),
        "oidc_exchanges",
        "purpose IN ('sign_in', 'reauthenticate', 'link')",
    )
    op.drop_constraint(
        op.f("ck_oidc_exchanges_session_matches_purpose"), "oidc_exchanges", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_oidc_exchanges_session_matches_purpose"),
        "oidc_exchanges",
        "(purpose IN ('reauthenticate', 'link')) = (session_id IS NOT NULL)",
    )


def downgrade() -> None:
    op.execute("DELETE FROM oidc_exchanges WHERE purpose = 'link'")
    op.drop_constraint(
        op.f("ck_oidc_exchanges_session_matches_purpose"), "oidc_exchanges", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_oidc_exchanges_session_matches_purpose"),
        "oidc_exchanges",
        "(purpose = 'reauthenticate') = (session_id IS NOT NULL)",
    )
    op.drop_constraint(op.f("ck_oidc_exchanges_purpose_known"), "oidc_exchanges", type_="check")
    op.create_check_constraint(
        op.f("ck_oidc_exchanges_purpose_known"),
        "oidc_exchanges",
        "purpose IN ('sign_in', 'reauthenticate')",
    )

    op.execute("DELETE FROM auth_tokens WHERE purpose = 'oidc_sign_up'")
    op.drop_constraint(
        op.f("ck_auth_tokens_provider_matches_purpose"), "auth_tokens", type_="check"
    )
    op.drop_constraint(op.f("ck_auth_tokens_account_unless_sign_up"), "auth_tokens", type_="check")
    op.create_check_constraint(
        op.f("ck_auth_tokens_account_unless_sign_up"),
        "auth_tokens",
        "(purpose = 'sign_up') = (account_id IS NULL)",
    )
    op.drop_constraint(op.f("ck_auth_tokens_purpose_known"), "auth_tokens", type_="check")
    op.create_check_constraint(
        op.f("ck_auth_tokens_purpose_known"),
        "auth_tokens",
        "purpose IN ('sign_up', 'email_change', 'password_reset')",
    )
    op.drop_column("auth_tokens", "subject")
    op.drop_column("auth_tokens", "issuer")
