"""The email outbox, and the mark of an address the provider cannot deliver to (ADR-0041).

The outbox has one row per email, written in the transaction that asks for it.

The row keeps the recipient from the day it is written, so a message can still go out after the
account's address was anonymized. The content is cleared as soon as the row is final: no working
link, which may carry a secret token, stays in the database. What stays for the retention delay
is which email, to whom, when and with what result (ADR-0079).
"""

import datetime as dt
import uuid

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, func, text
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


BOUNCED = "bounced"
COMPLAINED = "complained"
SUPPRESSED = "suppressed"


class EmailDeliverability(Base):
    """The mark of an address the provider cannot deliver to, one row per account (ADR-0041).

    It holds the address the event concerned, not the account's current one: the mark counts only
    while the account's address is still that one, which is compared when the mark is read, so
    changing the address clears it with no other write. The newest event wins (`marked_at` is the
    event's own instant), so a late event never overwrites a newer one.
    """

    __tablename__ = "email_deliverability"
    __table_args__ = (
        CheckConstraint("reason IN ('bounced', 'complained', 'suppressed')", name="reason_known"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    address: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    marked_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
