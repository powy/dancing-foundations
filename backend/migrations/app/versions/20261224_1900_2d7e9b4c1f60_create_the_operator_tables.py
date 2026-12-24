"""create the operator tables

An operator of the backoffice is an identity of its own, tied to no account (ADR-0116): the
operator, the password hash apart, the second factors with the recovery codes, the sessions and
the invitations. The rights of the application role are in the next revision, so that a project
that gives the backoffice a role of its own changes that one only (ADR-0114).

Revision ID: 2d7e9b4c1f60
Revises: e1b7c3a95d28
Create Date: 2026-12-24 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "2d7e9b4c1f60"
down_revision: str | Sequence[str] | None = "e1b7c3a95d28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "operators",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("invited_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        _set_by_default("created_at"),
        _set_by_default("updated_at"),
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sign_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "email = lower(btrim(email)) AND position('@' IN email) > 1"
            " AND octet_length(email) <= 254",
            name=op.f("ck_operators_email_is_normalized"),
        ),
        sa.CheckConstraint("display_name <> ''", name=op.f("ck_operators_display_name_not_empty")),
        sa.CheckConstraint(
            "role IN ('support', 'operations', 'lead')", name=op.f("ck_operators_role_is_known")
        ),
        sa.CheckConstraint(
            "status IN ('invited', 'active', 'suspended')",
            name=op.f("ck_operators_status_is_known"),
        ),
        sa.CheckConstraint(
            "(status = 'suspended') = (suspended_at IS NOT NULL)",
            name=op.f("ck_operators_suspended_has_its_instant"),
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_operators_version_positive")),
        sa.ForeignKeyConstraint(
            ["invited_by"], ["operators.id"], name=op.f("fk_operators_invited_by_operators")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operators")),
        sa.UniqueConstraint("email", name=op.f("uq_operators_email")),
    )
    op.create_table(
        "operator_credentials",
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        _set_by_default("updated_at"),
        sa.CheckConstraint(
            "password_hash LIKE '$argon2id$%'",
            name=op.f("ck_operator_credentials_hash_is_argon2id"),
        ),
        sa.ForeignKeyConstraint(
            ["operator_id"],
            ["operators.id"],
            name=op.f("fk_operator_credentials_operator_id_operators"),
        ),
        sa.PrimaryKeyConstraint("operator_id", name=op.f("pk_operator_credentials")),
    )
    op.create_table(
        "operator_factors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("encrypted_secret", sa.LargeBinary(), nullable=True),
        sa.Column("key_id", sa.Text(), nullable=True),
        sa.Column("last_accepted_step", sa.BigInteger(), nullable=True),
        sa.Column("recovery_code_hashes", postgresql.ARRAY(sa.LargeBinary()), nullable=True),
        _set_by_default("created_at"),
        sa.CheckConstraint(
            "(type = 'totp' AND encrypted_secret IS NOT NULL AND key_id IS NOT NULL"
            " AND recovery_code_hashes IS NULL)"
            " OR (type = 'recovery_codes' AND encrypted_secret IS NULL AND key_id IS NULL"
            " AND last_accepted_step IS NULL AND recovery_code_hashes IS NOT NULL)",
            name=op.f("ck_operator_factors_data_follows_type"),
        ),
        sa.CheckConstraint(
            "length(encrypted_secret) = 48",
            name=op.f("ck_operator_factors_encrypted_secret_is_48_bytes"),
        ),
        sa.CheckConstraint(
            "key_id ~ '^[0-9a-f]{16}$'", name=op.f("ck_operator_factors_key_id_is_16_hex_digits")
        ),
        sa.CheckConstraint(
            "cardinality(recovery_code_hashes) <= 10",
            name=op.f("ck_operator_factors_ten_recovery_codes"),
        ),
        sa.ForeignKeyConstraint(
            ["operator_id"],
            ["operators.id"],
            name=op.f("fk_operator_factors_operator_id_operators"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operator_factors")),
    )
    op.create_index(op.f("ix_operator_factors_operator_id"), "operator_factors", ["operator_id"])
    op.create_index(
        "uq_operator_factors_one_recovery_set",
        "operator_factors",
        ["operator_id"],
        unique=True,
        postgresql_where=sa.text("type = 'recovery_codes'"),
    )
    op.create_table(
        "operator_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("second_factor", sa.Text(), nullable=False),
        _set_by_default("created_at"),
        _set_by_default("last_seen_at"),
        _set_by_default("second_factor_proved_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(token_hash) = 32", name=op.f("ck_operator_sessions_token_hash_is_a_sha256")
        ),
        sa.CheckConstraint(
            "second_factor IN ('totp', 'recovery_code')",
            name=op.f("ck_operator_sessions_second_factor_is_known"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_operator_sessions_expires_after_creation")
        ),
        sa.ForeignKeyConstraint(
            ["operator_id"],
            ["operators.id"],
            name=op.f("fk_operator_sessions_operator_id_operators"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operator_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_operator_sessions_token_hash")),
    )
    op.create_index(op.f("ix_operator_sessions_operator_id"), "operator_sessions", ["operator_id"])
    op.create_table(
        "operator_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("enrollment_code_hash", sa.LargeBinary(), nullable=False),
        _set_by_default("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(token_hash) = 32", name=op.f("ck_operator_invitations_token_hash_is_a_sha256")
        ),
        sa.CheckConstraint(
            "length(enrollment_code_hash) = 32",
            name=op.f("ck_operator_invitations_enrollment_code_hash_is_a_sha256"),
        ),
        sa.CheckConstraint(
            "accepted_at IS NULL OR revoked_at IS NULL",
            name=op.f("ck_operator_invitations_accepted_or_revoked_not_both"),
        ),
        sa.ForeignKeyConstraint(
            ["operator_id"],
            ["operators.id"],
            name=op.f("fk_operator_invitations_operator_id_operators"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operator_invitations")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_operator_invitations_token_hash")),
    )
    op.create_index(
        "uq_operator_invitations_one_open_per_operator",
        "operator_invitations",
        ["operator_id"],
        unique=True,
        postgresql_where=sa.text("accepted_at IS NULL AND revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("operator_invitations")
    op.drop_table("operator_sessions")
    op.drop_table("operator_factors")
    op.drop_table("operator_credentials")
    op.drop_table("operators")


def _set_by_default(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )
