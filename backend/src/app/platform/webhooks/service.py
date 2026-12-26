"""Storing a received event and queueing its processing, in one transaction (ADR-0066 rules 3, 4).

The event's row and its job are written on the caller's session, so both exist or neither does:
a job never points at an event that was rolled back. The unique constraint on the provider and
the sender's event identifier deduplicates; a duplicate writes and queues nothing.
"""

import uuid
from dataclasses import dataclass
from typing import assert_never

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.tasks.api import AlreadyQueued, Enqueued, enqueue
from app.platform.webhooks.models import WebhookEvent
from app.platform.webhooks.tasks import PROCESS_WEBHOOK_EVENT, ProcessWebhookEventArguments


@dataclass(frozen=True)
class Stored:
    """A new event: its row and its processing job are written."""

    event_id: uuid.UUID


@dataclass(frozen=True)
class Duplicate:
    """The provider sent this event before: nothing was written."""


async def store_and_queue(
    session: AsyncSession, *, provider: str, delivery_id: str, event_type: str, payload: str
) -> Stored | Duplicate:
    """Write the event and its job on `session`; never commits."""
    identifier = new_identifier()
    inserted = await session.scalar(
        insert(WebhookEvent)
        .values(
            id=identifier,
            provider=provider,
            delivery_id=delivery_id,
            event_type=event_type,
            payload=payload,
        )
        .on_conflict_do_nothing(index_elements=[WebhookEvent.provider, WebhookEvent.delivery_id])
        .returning(WebhookEvent.id)
    )
    if inserted is None:
        return Duplicate()
    outcome = await enqueue(
        session, PROCESS_WEBHOOK_EVENT, ProcessWebhookEventArguments(event_id=identifier)
    )
    match outcome:
        case Enqueued():
            return Stored(identifier)
        case AlreadyQueued():
            # No queueing key is given, so this cannot happen: it would be a bug.
            raise RuntimeError("the event's job was refused for a queueing key it does not have")
        case _:
            assert_never(outcome)
