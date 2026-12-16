"""The `items` table: the example entity, owned by an organization (C03, ADR-0044)."""

import datetime as dt
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

TITLE_MAX_LENGTH = 200
DESCRIPTION_MAX_LENGTH = 5000


class Item(Base):
    """An item. It belongs to its organization; `created_by` says who made it, not who owns it."""

    __tablename__ = "items"
    __table_args__ = (
        CheckConstraint(
            f"char_length(title) BETWEEN 1 AND {TITLE_MAX_LENGTH}", name="title_length"
        ),
        CheckConstraint(
            f"description IS NULL OR char_length(description) <= {DESCRIPTION_MAX_LENGTH}",
            name="description_length",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        # The convention of ADR-0044: a table that refers to this one does so with the
        # organization too, so a reference never crosses organizations.
        UniqueConstraint("organization_id", "id"),
        # The list's order, newest first with the identifier breaking ties (ADR-0060).
        Index(None, "organization_id", "created_at", "id"),
        # An account's deletion looks the items it created up by author.
        Index(None, "created_by"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    # Added by every update (ADR-0067); read-only for the client.
    version: Mapped[int] = mapped_column(BigInteger, server_default="1")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# The order by title, then newest first (ADR-0061). It serves that order alone, the directions
# being mixed; it is named in full since an expression has no column name for the convention.
Index(
    "ix_items_organization_id_title_created_at_id",
    Item.organization_id,
    Item.title,
    Item.created_at.desc(),
    Item.id.desc(),
)
