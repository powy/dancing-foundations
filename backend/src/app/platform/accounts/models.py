"""The terms of use an account accepted (C09, ADR-0072).

The application owns this table; the account it refers to belongs to the authentication package.
`accounts` is declared here by its key only, so the foreign key resolves: the package's migrations
create the real table, and the autogeneration leaves it out on both sides (ADR-0011).
"""

import datetime as dt
import uuid

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Table, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# Only the key the foreign key needs; never created from here.
Table("accounts", Base.metadata, Column("id", Uuid, primary_key=True))


class TermsAcceptance(Base):
    __tablename__ = "terms_acceptances"
    __table_args__ = (CheckConstraint("version <> ''", name="version_not_empty"),)

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    version: Mapped[str] = mapped_column(Text, primary_key=True)
    accepted_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
