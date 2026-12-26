"""What the application keeps of an account: the terms it accepted and its profile (C09, ADR-0072).

The application owns these tables; the account it refers to belongs to the authentication package.
`accounts` is declared here by its key only, so the foreign key resolves: the package's migrations
create the real table, and the autogeneration leaves it out on both sides (ADR-0011).
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Table,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# Only the key the foreign key needs; never created from here.
Table("accounts", Base.metadata, Column("id", Uuid, primary_key=True), extend_existing=True)


class TermsAcceptance(Base):
    __tablename__ = "terms_acceptances"
    __table_args__ = (CheckConstraint("version <> ''", name="version_not_empty"),)

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    version: Mapped[str] = mapped_column(Text, primary_key=True)
    accepted_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Profile(Base):
    """What others see of an account (ADR-0072); the account's registration is the package's.

    A person's name is not asked at sign-up, so `display_name` is empty until they give one. The
    avatar comes with the file storage.
    """

    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint("display_name <> ''", name="display_name_not_empty"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    # Added by every change of the profile, in the statement that checks it (ADR-0067).
    version: Mapped[int] = mapped_column(BigInteger, server_default="1")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AccountSettingsRow(Base):
    """The stored settings of an account (ADR-0016): a version and one validated JSONB document.

    A row is written by the first change; an account with none reads the defaults. The version
    is the optimistic lock of ADR-0067, checked in the statement that changes the row.
    """

    __tablename__ = "account_settings"
    __table_args__ = (
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("jsonb_typeof(document) = 'object'", name="document_is_an_object"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    version: Mapped[int] = mapped_column(BigInteger)
    document: Mapped[dict[str, Any]] = mapped_column(JSONB)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
