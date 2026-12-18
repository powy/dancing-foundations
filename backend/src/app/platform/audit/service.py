"""Writing an audit event, in the transaction of the action it describes (ADR-0077, point 4).

`record_event` adds the line to the caller's session and flushes it: it never commits, so a
rolled-back action takes its event with it, and an event the database refuses fails the action.
The details are checked against the action's declaration before anything is written.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from opentelemetry import trace
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.core.request_id import current_request_id
from app.platform.audit.models import AuditEvent
from app.platform.audit.registry import AuditAction, Details


@dataclass(frozen=True)
class Actor:
    """The person responsible for an action: an account, an operator or the system (ADR-0077)."""

    type: Literal["account", "operator", "system"]
    id: uuid.UUID | None


def account_actor(account_id: uuid.UUID) -> Actor:
    return Actor("account", account_id)


@dataclass(frozen=True)
class Target:
    """What an action applies to, by identifier."""

    type: str
    id: uuid.UUID


class DetailsNotAllowedError(Exception):
    """The details given are not the ones the action's code declares: a bug of the caller."""


def trace_id_of_current_span() -> str | None:
    """The trace of the request being handled, as 32 hexadecimal digits, or `None` outside one."""
    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


def event_values(  # noqa: PLR0913 - the columns of one line, each needed
    action: AuditAction,
    actor: Actor,
    organization_id: uuid.UUID | None,
    target: Target | None,
    details: Details,
    occurred_at: dt.datetime,
    operation_id: uuid.UUID | None,
) -> dict[str, Any]:
    """The columns of one line, after checking the details are the action's own."""
    if type(details) is not action.details:
        message = f"{action.code} allows {action.details.__name__}, not {type(details).__name__}"
        raise DetailsNotAllowedError(message)
    return {
        "id": new_identifier(),
        "occurred_at": occurred_at,
        "actor_type": actor.type,
        "actor_id": actor.id,
        "organization_id": organization_id,
        "action": action.code,
        "target_type": None if target is None else target.type,
        "target_id": None if target is None else target.id,
        "operation_id": operation_id,
        "details": details.model_dump(mode="json"),
        "request_id": current_request_id.get(),
        "trace_id": trace_id_of_current_span(),
    }


async def record_event(  # noqa: PLR0913 - the columns of one line, each needed
    session: AsyncSession,
    action: AuditAction,
    actor: Actor,
    organization_id: uuid.UUID | None,
    target: Target | None,
    details: Details,
    occurred_at: dt.datetime,
    operation_id: uuid.UUID | None = None,
) -> None:
    """Add an event to the caller's transaction; the caller owns the commit."""
    values = event_values(
        action, actor, organization_id, target, details, occurred_at, operation_id
    )
    session.add(AuditEvent(**values))
    await session.flush()
