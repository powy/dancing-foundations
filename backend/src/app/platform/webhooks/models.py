"""The webhook events received: one row per event the provider sent, once (ADR-0066, ADR-0079).

The raw content is kept as received, for debugging and to replay a processing step, for a limited
time: it often holds personal data (an address), so the delay is listed with the other retention
delays of the privacy policy (C06). The unique constraint on the provider and the sender's
delivery identifier is what deduplicates: a second delivery of an event finds its row and does
nothing.
"""

import datetime as dt
import uuid

from sqlalchemy import DateTime, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("provider", "delivery_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(Text)
    # The sender's identifier of the delivery (`svix-id`), the deduplication key.
    delivery_id: Mapped[str] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text)
    payload: Mapped[str] = mapped_column(Text)
    received_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
