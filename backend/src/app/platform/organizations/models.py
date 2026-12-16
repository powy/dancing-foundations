"""The organizations and the memberships that tie accounts to them (ADR-0044, ADR-0072).

The application owns these tables; the account they refer to belongs to the authentication
package. `accounts` is declared here by its key only, so the foreign keys resolve: the package's
migrations create the real table, and the autogeneration leaves it out on both sides (ADR-0011).
"""

import datetime as dt
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# Only the key the foreign keys need; never created from here.
Table("accounts", Base.metadata, Column("id", Uuid, primary_key=True), extend_existing=True)

OWNER = "owner"


class Organization(Base):
    """The unit that owns business data. A personal one has no name: the interface writes it."""

    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint("version >= 1", name="version_positive"),
        # The flag and the account it belongs to say the same thing: the database holds both
        # to it, and one account cannot have two personal organizations (unique below).
        CheckConstraint(
            "is_personal = (personal_account_id IS NOT NULL)", name="personal_has_its_account"
        ),
        # A personal organization's name is computed in the account's language (ADR-0054); any
        # other has one.
        CheckConstraint(
            "(is_personal AND name IS NULL) OR (NOT is_personal AND name IS NOT NULL AND name <> '')",
            name="name_follows_the_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    is_personal: Mapped[bool] = mapped_column(Boolean)
    # Set only while the organization is personal; unique, so an account has at most one.
    personal_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id"), unique=True
    )
    name: Mapped[str | None] = mapped_column(Text)
    # Added by every change of the name, in the statement that checks it (ADR-0067).
    version: Mapped[int] = mapped_column(BigInteger, server_default="1")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Membership(Base):
    """An account's place in an organization, with one role (ADR-0044)."""

    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint("role IN ('owner', 'admin', 'member')", name="role_is_known"),
        # The convention of ADR-0044: a table that references this one does so with the
        # organization too.
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "account_id"),
        # An account's organizations, its default one and its deletion look up by account.
        Index(None, "account_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
