"""The `item_attachments` table: the link between an item and a file (ADR-0055, ADR-0044)."""

import datetime as dt
import uuid

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ItemAttachment(Base):
    """A file attached to an item. The file's own row says what is stored; this one says where it belongs."""

    __tablename__ = "item_attachments"
    __table_args__ = (
        # Composite references (ADR-0044): the item and the file are the organization's.
        ForeignKeyConstraint(["organization_id", "item_id"], ["items.organization_id", "items.id"]),
        ForeignKeyConstraint(["organization_id", "file_id"], ["files.organization_id", "files.id"]),
        # A file is attached once.
        UniqueConstraint("organization_id", "file_id"),
        # The list of an item's attachments, oldest first.
        Index(None, "organization_id", "item_id", "created_at", "id"),
        Index(None, "created_by"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
