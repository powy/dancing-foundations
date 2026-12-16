"""The audit log's table (ADR-0077, ADR-0081).

A line is written once and never changed: the application role holds `SELECT` and `INSERT` on
the table and nothing else. No foreign key leaves it or reaches it, so deleting an organization
or an account never erases its events (ADR-0077, point 2), which is why it is the one table with
an `organization_id` that is not a reference (rule 1 of AGENTS.md). The recording date is
overwritten by the database on every insert.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, Text, Uuid, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("actor_type IN ('account', 'operator', 'system')", name="actor_type_known"),
        CheckConstraint("jsonb_typeof(details) = 'object'", name="details_is_object"),
        # The organization's events in order, for the cursor pagination of the Activity page
        # (ADR-0060, ADR-0077).
        Index(None, "organization_id", "occurred_at", "id"),
        # The purge counts from the recording date (ADR-0081).
        Index(None, "recorded_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    # When it happened (the application's clock); `recorded_at` is the database's.
    occurred_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    actor_type: Mapped[str] = mapped_column(Text)
    # No foreign key on the three identifiers: the log outlives what it describes (ADR-0077).
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str | None] = mapped_column(Text)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    operation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Only the fields the action's code allows (`registry.py`).
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    request_id: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(Text)
