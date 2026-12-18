"""The Activity page's route: `GET /api/orgs/{organization_id}/activity` (ADR-0077, point 8).

It lists the organization's audit events that customers may see, newest first, in pages with an
opaque cursor (ADR-0060). It goes through the organization context (ADR-0054), so a non-member
gets the same `404` as for every route under the organization, and asks `can()` for `audit.read`
(owners by default, ADR-0045) again in its own unit of work with the membership read afresh.

The response names the actor and the target by identifier and type only, with the details the
action's code allows: an address or a name is never in the log, and an actor or a target that no
longer exists is the reader's to show as deleted (ADR-0077, point 2). The action code is the
stable key the page translates.
"""

import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import format_instant, utc_now
from app.core.contract_route import api_router
from app.core.current_session import NO_STORE
from app.core.pagination import (
    Position,
    clamp_page_size,
    context_hash,
    decode_cursor,
    encode_cursor,
)
from app.core.problem_codes import (
    FIELD_INVALID,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problem_openapi import problem_responses
from app.core.problems import FieldError, build_problem_response, problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.audit.api import StoredEvent, list_visible_events
from app.platform.organizations.context import (
    OrganizationContext,
    find_organization_context,
    require_organization_context,
)
from app.platform.organizations.permissions import Action, can

router = api_router()

# The retention of `audit_events` (ADR-0079): older events are not shown, purged or not.
RETENTION = dt.timedelta(days=365)

MAX_CURSOR_LENGTH = 512
ENDPOINT = "organization_activity_list"
Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class ActivityEvent(BaseModel):
    """One event of the organization's activity."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    occurred_at: Instant
    actor_type: str
    # `null` unless the actor is an account.
    actor_id: uuid.UUID | None
    # The code of the action, such as `membership.invited`.
    action: str
    target_type: str | None
    target_id: uuid.UUID | None
    # Only what the action's code allows.
    details: dict[str, Any]


class ActivityPage(BaseModel):
    """A page of events, newest first, and the cursor of the next page when there is one."""

    model_config = ConfigDict(frozen=True)

    items: list[ActivityEvent]
    next_cursor: str | None


def _event(stored: StoredEvent) -> ActivityEvent:
    return ActivityEvent(
        id=stored.id,
        occurred_at=format_instant(stored.occurred_at),
        actor_type=stored.actor_type,
        # Only an account is an identifier customers may see: never an operator's.
        actor_id=stored.actor_id if stored.actor_type == "account" else None,
        action=stored.action,
        target_type=stored.target_type,
        target_id=stored.target_id,
        details=stored.details,
    )


def _next_cursor(items: list[StoredEvent], limit: int, context: str) -> str | None:
    """The cursor after the last item, only when the query found more than a page."""
    if len(items) <= limit:
        return None
    last = items[limit - 1]
    return encode_cursor(Position(last.occurred_at, last.id), context)


@router.get(
    "/api/orgs/{organization_id}/activity",
    operation_id=ENDPOINT,
    response_model=ActivityPage,
    responses={
        200: {
            "description": "A page of the organization's actions, newest first.",
            "headers": {
                "Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}}
            },
        },
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED),
    },
)
async def organization_activity_list(
    request: Request,
    response: Response,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    cursor: Annotated[
        str | None,
        Query(max_length=MAX_CURSOR_LENGTH, description="The `next_cursor` of the previous page."),
    ] = None,
    limit: Annotated[
        int | None,
        Query(description="The page size: 50 by default, 100 at most; a larger one is capped."),
    ] = None,
) -> ActivityPage | Response:
    binding = context_hash(ENDPOINT, str(context.organization_id))
    binding = context_hash(ENDPOINT, str(context.organization_id))
    size = clamp_page_size(limit)
    async with unit_of_work(engine_of(request)) as session:
        # The membership may have changed since the dependency read it: ask again.
        current = await find_organization_context(
            session, context.organization_id, context.account_id
        )
        if current is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(current.role, Action.AUDIT_READ):
            return problem(FORBIDDEN, headers=NO_STORE)
        # The cursor is read after the permission: a refused caller learns nothing, not even this.
        after = None if cursor is None else decode_cursor(cursor, binding)
        if cursor is not None and after is None:
            error = FieldError(location=("query", "cursor"), code=FIELD_INVALID.code, params={})
            return build_problem_response(
                VALIDATION_FAILED,
                NoParams(),
                errors=(error,),
                request_id=current_request_id.get(),
                headers=NO_STORE,
            )
        found = await list_visible_events(
            session, context.organization_id, after, size + 1, utc_now() - RETENTION
        )
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return ActivityPage(
        items=[_event(stored) for stored in found[:size]],
        next_cursor=_next_cursor(found, size, binding),
    )
