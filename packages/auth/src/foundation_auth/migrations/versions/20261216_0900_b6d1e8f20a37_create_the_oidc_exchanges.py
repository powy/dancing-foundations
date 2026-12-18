"""create the oidc exchanges

`oidc_exchanges`: the short-lived server-side record of one sign-in or re-authentication through an
external provider (ADR-0017). It holds what the return from the provider must match: the hash of
the `state` sent to the browser, the hash of a value only that browser holds, the `nonce` the identity token must carry and the PKCE verifier
the code is exchanged with. None of them is ever kept in the session cookie. A row is consumed by
one statement, so a return that is replayed finds nothing.

A re-authentication row names the session it was started from: the return must come back to the
same session, and ends with the session if it is deleted. Rights are explicit (ADR-0081): the
application role may read, insert, update and delete; expired rows are purged daily (ADR-0079).

Revision ID: b6d1e8f20a37
Revises: 9e2c7b41d6a8
Create Date: 2026-12-16 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6d1e8f20a37"
down_revision: str | Sequence[str] | None = "9e2c7b41d6a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oidc_exchanges",
        # The SHA-256 of the `state` value: only the hash is stored, like every token.
        sa.Column("state_hash", sa.LargeBinary(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("nonce", sa.Text(), nullable=False),
        sa.Column("code_verifier", sa.Text(), nullable=False),
        # The SHA-256 of a value the browser that started the exchange holds in a cookie of its
        # own: a return from another browser finds nothing.
        sa.Column("browser_hash", sa.LargeBinary(), nullable=False),
        # The session a re-authentication was started from; empty for a sign-in.
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('sign_in', 'reauthenticate')",
            name=op.f("ck_oidc_exchanges_purpose_known"),
        ),
        sa.CheckConstraint(
            "octet_length(state_hash) = 32", name=op.f("ck_oidc_exchanges_state_hash_is_32_bytes")
        ),
        sa.CheckConstraint(
            "octet_length(browser_hash) = 32",
            name=op.f("ck_oidc_exchanges_browser_hash_is_32_bytes"),
        ),
        # A re-authentication belongs to a session, a sign-in to none.
        sa.CheckConstraint(
            "(purpose = 'reauthenticate') = (session_id IS NOT NULL)",
            name=op.f("ck_oidc_exchanges_session_matches_purpose"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_oidc_exchanges_expiry_after_creation")
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name=op.f("fk_oidc_exchanges_session_id_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("state_hash", name=op.f("pk_oidc_exchanges")),
    )
    # The purge walks the rows by their expiry; the cascade looks them up by session.
    op.create_index(op.f("ix_oidc_exchanges_expires_at"), "oidc_exchanges", ["expires_at"])
    op.create_index(op.f("ix_oidc_exchanges_session_id"), "oidc_exchanges", ["session_id"])
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON oidc_exchanges TO {_application_role()}")


def downgrade() -> None:
    op.drop_table("oidc_exchanges")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
