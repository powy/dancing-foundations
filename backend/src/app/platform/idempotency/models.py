"""The stored idempotency keys (ADR-0068, ADR-0079).

A key belongs to the account that sent it, so two accounts never meet on the same value. The row
holds a fingerprint of the whole request (method, route and body), never the request itself, and,
once the operation succeeded, its status, its body and the few headers a replay must repeat.
It holds no credential: only a successful response is stored, and never a `Set-Cookie`.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, SmallInteger, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

IN_PROGRESS = "in_progress"
COMPLETE = "complete"


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        CheckConstraint("state IN ('in_progress', 'complete')", name="state_known"),
        # The database is the last guard: a finished row has its response, an open one has none.
        CheckConstraint(
            "(state = 'complete' AND response_status IS NOT NULL AND response_body IS NOT NULL"
            " AND response_headers IS NOT NULL) OR (state = 'in_progress'"
            " AND response_status IS NULL AND response_body IS NULL AND response_headers IS NULL)",
            name="response_when_complete",
        ),
        CheckConstraint("char_length(fingerprint) = 64", name="fingerprint_is_sha256_hex"),
        Index("ix_idempotency_keys_created_at", "created_at"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("accounts.id"), primary_key=True)
    key: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    response_status: Mapped[int | None] = mapped_column(SmallInteger)
    response_body: Mapped[Any | None] = mapped_column(JSONB)
    response_headers: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
