"""Reading events: an organization's for the Activity page (ADR-0077, point 8), and whether an
operation already wrote one (`operation_has_event`), which a task asks and nobody is shown.

The query of the Activity page is always scoped to the organization it is given and to the actions the registry marks
as visible to customers: the raw row and its JSON never leave, only the declared details. The
order is newest first, the identifier breaking ties (ADR-0060).
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import Position
from app.platform.audit.models import AuditEvent
from app.platform.audit.registry import AUDIT_ACTIONS, AuditAction


@dataclass(frozen=True)
class StoredEvent:
    """One event as a reader sees it: no request or trace identifier, no operation."""

    id: uuid.UUID
    occurred_at: dt.datetime
    actor_type: str
    actor_id: uuid.UUID | None
    action: str
    target_type: str | None
    target_id: uuid.UUID | None
    details: dict[str, Any]


VISIBLE_ACTIONS = tuple(sorted(a.code for a in AUDIT_ACTIONS.values() if a.customer_visible))


def allowed_details(action: str, details: dict[str, Any]) -> dict[str, Any]:
    """Only the fields the action's code declares, whatever the stored object holds."""
    model = AUDIT_ACTIONS[action].details
    declared = {key: value for key, value in details.items() if key in model.model_fields}
    try:
        return model.model_validate(declared).model_dump(mode="json")
    except ValidationError:
        # A value the declaration does not accept is never shown (ADR-0047).
        return {}


async def operation_has_event(
    session: AsyncSession,
    action: AuditAction,
    organization_id: uuid.UUID | None,
    operation_id: uuid.UUID,
) -> bool:
    """Whether the operation already wrote this action, for a task that may record it twice.

    The organization the event is written with (or None) narrows the search to an index.
    """
    found = await session.scalar(
        select(AuditEvent.id)
        .where(
            AuditEvent.organization_id == organization_id,
            AuditEvent.action == action.code,
            AuditEvent.operation_id == operation_id,
        )
        .limit(1)
    )
    return found is not None


async def list_visible_events(
    session: AsyncSession,
    organization_id: uuid.UUID,
    after: Position | None,
    limit: int,
    not_before: dt.datetime,
) -> list[StoredEvent]:
    """Up to `limit` events after `after`, newest first, recorded at `not_before` or later."""
    statement = (
        select(AuditEvent)
        .where(
            AuditEvent.organization_id == organization_id,
            AuditEvent.action.in_(VISIBLE_ACTIONS),
            # Expiry is checked on read; the purge is not scheduled yet (rule 18, ADR-0079).
            AuditEvent.recorded_at >= not_before,
        )
        .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        .limit(limit)
    )
    if after is not None:
        statement = statement.where(
            tuple_(AuditEvent.occurred_at, AuditEvent.id) < tuple_(after.at, after.id)
        )
    rows = (await session.scalars(statement)).all()
    return [
        StoredEvent(
            id=row.id,
            occurred_at=row.occurred_at,
            actor_type=row.actor_type,
            actor_id=row.actor_id,
            action=row.action,
            target_type=row.target_type,
            target_id=row.target_id,
            details=allowed_details(row.action, row.details),
        )
        for row in rows
    ]
