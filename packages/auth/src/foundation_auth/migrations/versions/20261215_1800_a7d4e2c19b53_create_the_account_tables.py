"""create the account tables

The package's tables for accounts and their ways in (ADR-0072, ADR-0017, ADR-0018, ADR-0070):
`accounts`, `sign_in_methods`, `credentials`, `sessions`, `auth_tokens` and `auth_factors`
(present and unused at first). The log `auth_events` has its own revision after this one.

Identifiers are made by the application (ADR-0084), so no column has a generator. Instants are
`timestamptz`; token hashes are 32 bytes. What each value means is written, to the byte, in
`contract/stored-formats.md`. Rights are explicit (ADR-0081): no table receives `TRUNCATE`, and
an account is never deleted, only anonymized (ADR-0072), so `accounts` has no `DELETE`.

Revision ID: a7d4e2c19b53
Revises: c3a91f5e2b07
Create Date: 2026-12-15 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7d4e2c19b53"
down_revision: str | Sequence[str] | None = "c3a91f5e2b07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# What the application role may do with each table (ADR-0081). `accounts` keeps its rows for good.
RIGHTS = {
    "accounts": "SELECT, INSERT, UPDATE",
    "sign_in_methods": "SELECT, INSERT, DELETE",
    "credentials": "SELECT, INSERT, UPDATE, DELETE",
    "sessions": "SELECT, INSERT, UPDATE, DELETE",
    "auth_tokens": "SELECT, INSERT, UPDATE, DELETE",
    "auth_factors": "SELECT, INSERT, UPDATE, DELETE",
}


def _now_column(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'active'"), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        # An account is created only once its address is verified (ADR-0070, point 4).
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=False),
        _now_column("created_at"),
        _now_column("updated_at"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("inactivity_warned_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('active', 'blocked', 'being_deleted')",
            name=op.f("ck_accounts_status_known"),
        ),
        # The address is stored in its normalized form; the rest of the rule is the code's.
        sa.CheckConstraint(
            "email = lower(btrim(email)) AND position('@' IN email) > 1",
            name=op.f("ck_accounts_email_is_normalized"),
        ),
        # A longer value could not be indexed: refused as a validation error, not a failure.
        sa.CheckConstraint(
            "octet_length(email) <= 254", name=op.f("ck_accounts_email_is_at_most_254_bytes")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
        # Every account's address is verified, so the constraint needs no condition (ADR-0070).
        sa.UniqueConstraint("email", name=op.f("uq_accounts_email")),
    )

    op.create_table(
        "sign_in_methods",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        _now_column("created_at"),
        # The local method is identified by the account's identifier, never by the address.
        sa.CheckConstraint(
            "issuer <> 'local' OR subject = account_id::text",
            name=op.f("ck_sign_in_methods_local_subject_is_account_id"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_sign_in_methods_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sign_in_methods")),
        sa.UniqueConstraint("issuer", "subject", name=op.f("uq_sign_in_methods_issuer_subject")),
    )
    op.create_index(
        op.f("ix_sign_in_methods_account_id"), "sign_in_methods", ["account_id"], unique=False
    )

    op.create_table(
        "credentials",
        sa.Column("sign_in_method_id", sa.Uuid(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        _now_column("created_at"),
        _now_column("updated_at"),
        sa.CheckConstraint(
            "password_hash LIKE '$argon2id$%'", name=op.f("ck_credentials_hash_is_argon2id")
        ),
        # One row per local sign-in method, deleted with it (ADR-0072).
        sa.ForeignKeyConstraint(
            ["sign_in_method_id"],
            ["sign_in_methods.id"],
            name=op.f("fk_credentials_sign_in_method_id_sign_in_methods"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("sign_in_method_id", name=op.f("pk_credentials")),
    )

    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        # SHA-256 of the 256-bit token; the token itself is never stored (ADR-0018).
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("transport", sa.Text(), nullable=False),
        # Authentication assurance level, ready for a second factor (ADR-0017, ADR-0018).
        sa.Column("aal", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        _now_column("created_at"),
        _now_column("last_seen_at"),
        # The time of the last re-authentication, for "sudo mode" (ADR-0070, point 1).
        _now_column("reauthenticated_at"),
        # The absolute expiry; the idle expiry is `last_seen_at` plus a configured delay.
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_sessions_hash_is_32_bytes")
        ),
        sa.CheckConstraint(
            "transport IN ('cookie', 'bearer')", name=op.f("ck_sessions_transport_known")
        ),
        sa.CheckConstraint("aal IN (1, 2, 3)", name=op.f("ck_sessions_aal_known")),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_sessions_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_sessions_token_hash")),
    )
    op.create_index(op.f("ix_sessions_account_id"), "sessions", ["account_id"], unique=False)

    op.create_table(
        "auth_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        # SHA-256 of the 256-bit token, single use (ADR-0017).
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        # None for a pending sign-up: no account exists before its address is verified.
        sa.Column("account_id", sa.Uuid(), nullable=True),
        # The address the link was sent to, in normalized form: the sign-up's, the new one of an
        # email change, or the account's own for a password reset. It holds no password.
        sa.Column("email", sa.Text(), nullable=False),
        # The interface language of the email, for a sign-up (ADR-0070, point 4).
        sa.Column("language", sa.Text(), nullable=True),
        _now_column("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        # Set once, by the statement that consumes the token (single use, atomic).
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_auth_tokens_hash_is_32_bytes")
        ),
        # The address becomes `accounts.email` when the link is used: same rules.
        sa.CheckConstraint(
            "email = lower(btrim(email)) AND position('@' IN email) > 1 "
            "AND octet_length(email) <= 254",
            name=op.f("ck_auth_tokens_email_is_normalized"),
        ),
        sa.CheckConstraint(
            "purpose IN ('sign_up', 'email_change', 'password_reset')",
            name=op.f("ck_auth_tokens_purpose_known"),
        ),
        sa.CheckConstraint(
            "(purpose = 'sign_up') = (account_id IS NULL)",
            name=op.f("ck_auth_tokens_account_unless_sign_up"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_auth_tokens_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_auth_tokens_token_hash")),
    )
    op.create_index(op.f("ix_auth_tokens_account_id"), "auth_tokens", ["account_id"], unique=False)

    op.create_table(
        "auth_factors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        # Not constrained to a list: a second factor is an addition, not a migration (ADR-0017).
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column(
            "data",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        _now_column("created_at"),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_auth_factors_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_factors")),
    )
    op.create_index(
        op.f("ix_auth_factors_account_id"), "auth_factors", ["account_id"], unique=False
    )

    role = _application_role()
    for table, rights in RIGHTS.items():
        op.execute(f"GRANT {rights} ON {table} TO {role}")


def downgrade() -> None:
    for table in ("auth_factors", "auth_tokens", "sessions", "credentials", "sign_in_methods"):
        op.drop_table(table)
    op.drop_table("accounts")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
