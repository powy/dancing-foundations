"""The task that processes one stored webhook event (ADR-0066 rule 3, ADR-0052).

Idempotent: an event already processed does nothing, and the event's effects and its
`processed_at` are written in one transaction, so a crash leaves it unprocessed and the retry
applies it whole. The job carries the event's identifier only; the content stays in the table.
"""

import asyncio
import logging
import uuid

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.config import load_settings
from app.core.database import create_database_engine
from app.core.unit_of_work import unit_of_work
from app.platform.tasks.api import TaskDefinition, TaskRun, register_task
from app.platform.webhooks.models import WebhookEvent
from app.platform.webhooks.providers import PROVIDERS

logger = logging.getLogger(__name__)

# Four retries, waiting 5, 25, 125 then 625 seconds: a database that was away comes back.
RETRIES = 4
BACKOFF_BASE_SECONDS = 5


class ProcessWebhookEventArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: uuid.UUID


PROCESS_WEBHOOK_EVENT = TaskDefinition(
    name="platform.webhooks.process_event", arguments=ProcessWebhookEventArguments
)


async def process_event(engine: AsyncEngine, event_id: uuid.UUID) -> bool:
    """Apply the event once; return whether it was applied by this call."""
    async with unit_of_work(engine) as session:
        # The row is locked, so two runs of one job never apply it at the same time.
        row = (
            await session.execute(
                select(WebhookEvent.provider, WebhookEvent.payload, WebhookEvent.processed_at)
                .where(WebhookEvent.id == event_id)
                .with_for_update()
            )
        ).one_or_none()
        if row is None or row.processed_at is not None:
            return False
        provider = PROVIDERS.get(row.provider)
        if provider is None:
            raise RuntimeError("a stored event names a provider this application does not know")
        await provider.apply(session, row.payload)
        await session.execute(
            update(WebhookEvent).where(WebhookEvent.id == event_id).values(processed_at=utc_now())
        )
    return True


async def run_process_event(arguments: ProcessWebhookEventArguments, run: TaskRun) -> None:
    """The task body: its own engine for the run, closed before it ends."""
    engine = create_database_engine(load_settings())
    try:
        applied = await process_event(engine, arguments.event_id)
    except Exception, asyncio.CancelledError:
        # Nothing retries the event after its last attempt, failed or aborted by a worker that
        # stops: say which one, which the list of failed jobs does not (ADR-0079). The worker
        # logs the raised error itself, with its traceback.
        if run.is_last_attempt:
            message = "webhook event %s was given up: its last attempt did not end"
            logger.error(message, arguments.event_id)  # noqa: TRY400 - logged by the worker
        raise
    finally:
        await engine.dispose()
    logger.info("webhook event processed: %s", applied)


register_task(
    PROCESS_WEBHOOK_EVENT,
    run_process_event,
    retries=RETRIES,
    backoff_base_seconds=BACKOFF_BASE_SECONDS,
)
