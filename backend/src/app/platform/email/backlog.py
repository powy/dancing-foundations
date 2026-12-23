"""How many emails wait in the outbox and since when: what diagnostics reports (ADR-0074)."""

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.email.models import QUEUED, EmailOutbox


@dataclass(frozen=True)
class OutboxBacklog:
    queued: int
    oldest_queued_at: dt.datetime | None


async def outbox_backlog(session: AsyncSession) -> OutboxBacklog:
    """The queued emails and the creation time of the oldest; no address, no content."""
    row = (
        await session.execute(
            select(func.count(), func.min(EmailOutbox.created_at)).where(
                EmailOutbox.status == QUEUED
            )
        )
    ).one()
    return OutboxBacklog(queued=row[0], oldest_queued_at=row[1])
