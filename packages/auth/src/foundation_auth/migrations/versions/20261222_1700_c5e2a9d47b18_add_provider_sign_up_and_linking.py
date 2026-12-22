"""add provider sign-up and linking

Two additions for a person who comes through an external provider (ADR-0070, points 2 and 4):

- `auth_tokens` gets the purpose `oidc_sign_up`: the pending sign-up of an unknown sign-in method.
  It holds the provider's `issuer` and the person's `subject` beside the address the link was sent
  to, and the hash of a value held by the browser the person signed in from (the link must be used
  in that browser, so a link sent on to someone else creates nothing). It holds no account:
  nothing exists before our own link has verified the address. The new columns are empty for
  every other purpose, and the database checks it.
- `oidc_exchanges` gets the purpose `link`: the explicit linking of a provider to the account of a
  signed-in session, which, like a re-authentication, names the session it starts from.

The new checks are added `NOT VALID` here, which takes no long lock; the next revision validates
them (ADR-0075). The rights of both tables do not change (ADR-0081).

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
    op.add_column("auth_tokens", sa.Column("browser_hash", sa.LargeBinary(), nullable=True))
    op.execute(
        "-- squawk-ignore ban-drop-constraint\n"
        "ALTER TABLE auth_tokens DROP CONSTRAINT ck_auth_tokens_purpose_known"
    )
    op.execute(
        "ALTER TABLE auth_tokens ADD CONSTRAINT ck_auth_tokens_purpose_known CHECK "
        "(purpose IN ('sign_up', 'oidc_sign_up', 'email_change', 'password_reset')) NOT VALID"
    )
    op.execute(
        "-- squawk-ignore ban-drop-constraint\n"
        "ALTER TABLE auth_tokens DROP CONSTRAINT ck_auth_tokens_account_unless_sign_up"
    )
    op.execute(
        "ALTER TABLE auth_tokens ADD CONSTRAINT ck_auth_tokens_account_unless_sign_up CHECK "
        "((purpose IN ('sign_up', 'oidc_sign_up')) = (account_id IS NULL)) NOT VALID"
    )
    # A pending provider sign-up names its sign-in method and its browser; no other purpose does.
    op.execute(
        "ALTER TABLE auth_tokens ADD CONSTRAINT ck_auth_tokens_provider_matches_purpose CHECK "
        "((purpose = 'oidc_sign_up') = (issuer IS NOT NULL AND subject IS NOT NULL "
        "AND browser_hash IS NOT NULL) AND (issuer IS NULL) = (subject IS NULL) "
        "AND (issuer IS NULL) = (browser_hash IS NULL)) NOT VALID"
    )
    op.execute(
        "ALTER TABLE auth_tokens ADD CONSTRAINT ck_auth_tokens_browser_hash_is_32_bytes CHECK "
        "(browser_hash IS NULL OR octet_length(browser_hash) = 32) NOT VALID"
    )

    op.execute(
        "-- squawk-ignore ban-drop-constraint\n"
        "ALTER TABLE oidc_exchanges DROP CONSTRAINT ck_oidc_exchanges_purpose_known"
    )
    op.execute(
        "ALTER TABLE oidc_exchanges ADD CONSTRAINT ck_oidc_exchanges_purpose_known CHECK "
        "(purpose IN ('sign_in', 'reauthenticate', 'link')) NOT VALID"
    )
    op.execute(
        "-- squawk-ignore ban-drop-constraint\n"
        "ALTER TABLE oidc_exchanges DROP CONSTRAINT ck_oidc_exchanges_session_matches_purpose"
    )
    op.execute(
        "ALTER TABLE oidc_exchanges ADD CONSTRAINT ck_oidc_exchanges_session_matches_purpose "
        "CHECK ((purpose IN ('reauthenticate', 'link')) = (session_id IS NOT NULL)) NOT VALID"
    )


def downgrade() -> None:
    op.execute("DELETE FROM oidc_exchanges WHERE purpose = 'link'")
    op.execute(
        "ALTER TABLE oidc_exchanges DROP CONSTRAINT ck_oidc_exchanges_session_matches_purpose"
    )
    op.execute(
        "ALTER TABLE oidc_exchanges ADD CONSTRAINT ck_oidc_exchanges_session_matches_purpose "
        "CHECK ((purpose = 'reauthenticate') = (session_id IS NOT NULL))"
    )
    op.execute("ALTER TABLE oidc_exchanges DROP CONSTRAINT ck_oidc_exchanges_purpose_known")
    op.execute(
        "ALTER TABLE oidc_exchanges ADD CONSTRAINT ck_oidc_exchanges_purpose_known CHECK "
        "(purpose IN ('sign_in', 'reauthenticate'))"
    )

    op.execute("DELETE FROM auth_tokens WHERE purpose = 'oidc_sign_up'")
    op.execute("ALTER TABLE auth_tokens DROP CONSTRAINT ck_auth_tokens_browser_hash_is_32_bytes")
    op.execute("ALTER TABLE auth_tokens DROP CONSTRAINT ck_auth_tokens_provider_matches_purpose")
    op.execute("ALTER TABLE auth_tokens DROP CONSTRAINT ck_auth_tokens_account_unless_sign_up")
    op.execute(
        "ALTER TABLE auth_tokens ADD CONSTRAINT ck_auth_tokens_account_unless_sign_up CHECK "
        "((purpose = 'sign_up') = (account_id IS NULL))"
    )
    op.execute("ALTER TABLE auth_tokens DROP CONSTRAINT ck_auth_tokens_purpose_known")
    op.execute(
        "ALTER TABLE auth_tokens ADD CONSTRAINT ck_auth_tokens_purpose_known CHECK "
        "(purpose IN ('sign_up', 'email_change', 'password_reset'))"
    )
    op.drop_column("auth_tokens", "browser_hash")
    op.drop_column("auth_tokens", "subject")
    op.drop_column("auth_tokens", "issuer")
