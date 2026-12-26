"""The operators' tables: a separate identity, tied to no account (ADR-0116).

What the columns mean is in `contract/stored-formats.md`, "Operators"; every backend shares them.
"""

import datetime as dt
import uuid
from enum import StrEnum
from typing import Literal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class OperatorRole(StrEnum):
    """What an operator may do (ADR-0117); not an organization's role."""

    SUPPORT = "support"
    OPERATIONS = "operations"
    LEAD = "lead"


class OperatorStatus(StrEnum):
    """Only an active operator can sign in (BKO-R2)."""

    INVITED = "invited"
    ACTIVE = "active"
    SUSPENDED = "suspended"


# What proved the second factor: `ck_operator_sessions_second_factor_is_known`.
SecondFactor = Literal["totp", "recovery_code"]


class Operator(Base):
    """A person who runs the product. The password is in a table of its own (ADR-0116)."""

    __tablename__ = "operators"
    __table_args__ = (
        CheckConstraint(
            "email = lower(btrim(email)) AND position('@' IN email) > 1"
            " AND octet_length(email) <= 254",
            name="email_is_normalized",
        ),
        CheckConstraint("display_name <> ''", name="display_name_not_empty"),
        CheckConstraint("role IN ('support', 'operations', 'lead')", name="role_is_known"),
        CheckConstraint("status IN ('invited', 'active', 'suspended')", name="status_is_known"),
        CheckConstraint(
            "(status = 'suspended') = (suspended_at IS NOT NULL)", name="suspended_has_its_instant"
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        UniqueConstraint("email"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    # In its normalized form, like an account's; the same address may also be an account's.
    email: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    # The language of the emails sent to the operator.
    language: Mapped[str] = mapped_column(Text)
    # Empty for an operator created from the command line.
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operators.id"))
    version: Mapped[int] = mapped_column(BigInteger, server_default="1")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # A suspended operator's row is kept 12 months from here (ADR-0116).
    suspended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Kept here because the sessions are purged, and the list flags 90 days without one (BKO-R20).
    last_sign_in_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class OperatorCredential(Base):
    """An operator's password hash, apart so that no read of an operator loads it."""

    __tablename__ = "operator_credentials"
    __table_args__ = (CheckConstraint("password_hash LIKE '$argon2id$%'", name="hash_is_argon2id"),)

    operator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("operators.id"), primary_key=True)
    password_hash: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OperatorFactor(Base):
    """An authenticator, or the operator's set of recovery codes: `type` says which columns hold."""

    __tablename__ = "operator_factors"
    __table_args__ = (
        CheckConstraint(
            "(type = 'totp' AND encrypted_secret IS NOT NULL AND key_id IS NOT NULL"
            " AND recovery_code_hashes IS NULL)"
            " OR (type = 'recovery_codes' AND encrypted_secret IS NULL AND key_id IS NULL"
            " AND last_accepted_step IS NULL AND recovery_code_hashes IS NOT NULL)",
            name="data_follows_type",
        ),
        CheckConstraint("length(encrypted_secret) = 48", name="encrypted_secret_is_48_bytes"),
        CheckConstraint("key_id ~ '^[0-9a-f]{16}$'", name="key_id_is_16_hex_digits"),
        CheckConstraint("cardinality(recovery_code_hashes) <= 10", name="ten_recovery_codes"),
        Index(None, "operator_id"),
        Index(
            "uq_operator_factors_one_recovery_set",
            "operator_id",
            unique=True,
            postgresql_where=text("type = 'recovery_codes'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    operator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("operators.id"))
    type: Mapped[str] = mapped_column(Text)
    encrypted_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_id: Mapped[str | None] = mapped_column(Text)
    # Empty until a first code is accepted: the authenticator is not confirmed before.
    last_accepted_step: Mapped[int | None] = mapped_column(BigInteger)
    # The codes not used yet: a sign-in that uses one takes its hash out.
    recovery_code_hashes: Mapped[list[bytes] | None] = mapped_column(ARRAY(LargeBinary))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OperatorSession(Base):
    """A signed-in period of an operator; ending it deletes the row."""

    __tablename__ = "operator_sessions"
    __table_args__ = (
        CheckConstraint("length(token_hash) = 32", name="token_hash_is_a_sha256"),
        CheckConstraint(
            "second_factor IN ('totp', 'recovery_code')", name="second_factor_is_known"
        ),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        UniqueConstraint("token_hash"),
        Index(None, "operator_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    operator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("operators.id"))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary)
    second_factor: Mapped[SecondFactor] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # The last fresh proof (ADR-0116, rule 11); the sign-in is the first one.
    second_factor_proved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class OperatorPendingSignIn(Base):
    """A sign-in whose password was right and whose second factor is awaited (ADR-0116, rule 8).

    It is no session and opens nothing but its second step; that step deletes the row.
    """

    __tablename__ = "operator_pending_sign_ins"
    __table_args__ = (
        CheckConstraint("length(token_hash) = 32", name="token_hash_is_a_sha256"),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        UniqueConstraint("token_hash"),
        Index(None, "operator_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    operator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("operators.id"))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class OperatorInvitation(Base):
    """A pending enrollment: it takes the emailed link and the enrollment code (BKO-R7).

    Only the hashes of the two are stored. An open row past `expires_at` is expired, which is
    decided when it is read (ADR-0079).
    """

    __tablename__ = "operator_invitations"
    __table_args__ = (
        CheckConstraint("length(token_hash) = 32", name="token_hash_is_a_sha256"),
        CheckConstraint(
            "length(enrollment_code_hash) = 32", name="enrollment_code_hash_is_a_sha256"
        ),
        CheckConstraint(
            "accepted_at IS NULL OR revoked_at IS NULL", name="accepted_or_revoked_not_both"
        ),
        UniqueConstraint("token_hash"),
        Index(
            "uq_operator_invitations_one_open_per_operator",
            "operator_id",
            unique=True,
            postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    operator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("operators.id"))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary)
    enrollment_code_hash: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
