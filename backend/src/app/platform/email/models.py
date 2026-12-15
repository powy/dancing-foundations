"""The email outbox: one row per email, written in the transaction that asks for it (ADR-0041).

The row keeps the recipient from the day it is written, so a message can still go out after the
account's address was anonymized. The content is cleared as soon as the row is final: no working
link, which may carry a secret token, stays in the database. What stays for the retention delay
is which email, to whom, when and with what result (ADR-0079).
"""

import datetime as dt
import uuid

from sqlalchemy import CheckConstraint, DateTime, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

QUEUED = "queued"
SENT = "sent"
FAILED = "failed"


class EmailOutbox(Base):
    __tablename__ = "email_outbox"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'sent', 'failed')", name="status_known"),
        # The database is the last guard: a final row holds no content, a queued one has no end.
        CheckConstraint(
            "status = 'queued' OR (subject IS NULL AND text_body IS NULL AND html_body IS NULL)",
            name="final_row_has_no_content",
        ),
        CheckConstraint(
            "status <> 'queued' OR (subject IS NOT NULL AND text_body IS NOT NULL)",
            name="queued_row_has_content",
        ),
        CheckConstraint("(status = 'queued') = (finished_at IS NULL)", name="finished_when_final"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    recipient: Mapped[str] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    text_body: Mapped[str | None] = mapped_column(Text)
    html_body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
