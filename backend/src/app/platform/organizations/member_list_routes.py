"""The lists of an organization's members and of its pending invitations (C11, ADR-0060).

`GET /api/orgs/{organization_id}/members` is read by every member; `GET
/api/orgs/{organization_id}/invitations` by those who manage invitations (owners and admins). Both
go through the organization context (ADR-0054), so a non-member gets the same `404` as for every
route under the organization, and both ask `can()` (ADR-0045) again in their own unit of work, with
the membership read afresh. Each pages with an opaque cursor bound to its endpoint and organization
(ADR-0060).

The answers also say what the caller's role may do, as `can()` decides it, so a page shows only
what is not refused. That is a hint, never the check: each action asks `can()` again when it runs
(ADR-0047). The last owner's rule is a state check of the action, not a right, so it is not here.

A member's address is shown only to those who manage members, since a member has no need of the
others'; the name is the profile's, `null` until the person gives one.
"""

import datetime as dt
import uuid
from typing import Annotated

from fastapi import Depends, Query, Request, Response
from foundation_auth.tables import accounts
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import column, select, table, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.platform.organizations.context import (
    OrganizationContext,
    find_organization_context,
    require_organization_context,
)
from app.platform.organizations.models import Invitation, Membership
from app.platform.organizations.permissions import Action, Role, can

router = api_router()

MAX_CURSOR_LENGTH = 512
MEMBERS_ENDPOINT = "organization_member_list"
INVITATIONS_ENDPOINT = "organization_invitation_list"
Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

# The profile's name, read without importing the accounts module, which imports this one.
_profiles = table("profiles", column("account_id"), column("display_name"))


class MemberListItem(BaseModel):
    """One member and what the caller may do with them."""

    model_config = ConfigDict(frozen=True)

    account_id: uuid.UUID
    # `null` until the person gives one.
    display_name: str | None
    # `null` unless the caller manages members: owners and admins.
    email: str | None
    role: Role
    joined_at: Instant
    # The roles the caller may give them now, never their current one; empty when none.
    can_change_role_to: list[Role]
    # Removing them; leaving is the caller's own action, so this is `false` on the caller's row.
    can_remove: bool


class MemberPage(BaseModel):
    """A page of members, oldest first, with what the caller may do in the organization."""

    model_config = ConfigDict(frozen=True)

    items: list[MemberListItem]
    next_cursor: str | None
    # The caller's own role.
    role: Role
    # The roles the caller may invite with; empty for a member.
    can_invite_roles: list[Role]


class InvitationListItem(BaseModel):
    """A pending invitation: never its token."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    email: str
    role: Role
    invited_by: uuid.UUID
    created_at: Instant
    expires_at: Instant
    # An open invitation past its time: it can be sent again or revoked, not accepted.
    expired: bool
    # Sending it again and revoking it.
    can_manage: bool


class InvitationPage(BaseModel):
    """A page of pending invitations, newest first."""

    model_config = ConfigDict(frozen=True)

    items: list[InvitationListItem]
    next_cursor: str | None


class _MemberRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    account_id: uuid.UUID
    role: str
    created_at: dt.datetime
    display_name: str | None
    email: str


def _manages_members(role: Role) -> bool:
    """Whether the role may remove a plain member: owners and admins, who see the addresses."""
    return can(role, Action.MEMBER_REMOVE, target_role=Role.MEMBER)


def _member_item(caller: Role, row: _MemberRow, caller_id: uuid.UUID) -> MemberListItem:
    role = Role(row.role)
    is_caller = row.account_id == caller_id
    manager = _manages_members(caller)
    return MemberListItem(
        account_id=row.account_id,
        display_name=row.display_name,
        email=row.email if manager else None,
        role=role,
        joined_at=format_instant(row.created_at),
        can_change_role_to=[
            new
            for new in Role
            if new is not role
            and can(caller, Action.MEMBER_CHANGE_ROLE, target_role=role, new_role=new)
        ],
        can_remove=not is_caller and can(caller, Action.MEMBER_REMOVE, target_role=role),
    )


def _invalid_cursor() -> Response:
    error = FieldError(location=("query", "cursor"), code=FIELD_INVALID.code, params={})
    return build_problem_response(
        VALIDATION_FAILED,
        NoParams(),
        errors=(error,),
        request_id=current_request_id.get(),
        headers=NO_STORE,
    )


async def _read_members(
    session: AsyncSession, organization_id: uuid.UUID, after: Position | None, limit: int
) -> list[_MemberRow]:
    statement = (
        select(
            Membership.id,
            Membership.account_id,
            Membership.role,
            Membership.created_at,
            _profiles.c.display_name,
            accounts.c.email,
        )
        .join(accounts, accounts.c.id == Membership.account_id)
        .outerjoin(_profiles, _profiles.c.account_id == Membership.account_id)
        .where(Membership.organization_id == organization_id)
        .order_by(Membership.created_at, Membership.id)
        .limit(limit)
    )
    if after is not None:
        statement = statement.where(
            tuple_(Membership.created_at, Membership.id) > tuple_(after.at, after.id)
        )
    rows = (await session.execute(statement)).all()
    return [_MemberRow.model_validate(row, from_attributes=True) for row in rows]


async def _read_invitations(
    session: AsyncSession, organization_id: uuid.UUID, after: Position | None, limit: int
) -> list[Invitation]:
    statement = (
        select(Invitation)
        .where(
            Invitation.organization_id == organization_id,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .order_by(Invitation.created_at.desc(), Invitation.id.desc())
        .limit(limit)
    )
    if after is not None:
        statement = statement.where(
            tuple_(Invitation.created_at, Invitation.id) < tuple_(after.at, after.id)
        )
    return list((await session.scalars(statement)).all())


@router.get(
    "/api/orgs/{organization_id}/members",
    operation_id=MEMBERS_ENDPOINT,
    response_model=MemberPage,
    responses={
        200: {
            "description": "A page of the members, oldest first, with what the caller may do.",
            "headers": {
                "Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}}
            },
        },
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED),
    },
)
async def organization_member_list(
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
) -> MemberPage | Response:
    binding = context_hash(MEMBERS_ENDPOINT, str(context.organization_id))
    size = clamp_page_size(limit)
    async with unit_of_work(engine_of(request)) as session:
        # The membership may have changed since the dependency read it: ask again.
        current = await find_organization_context(
            session, context.organization_id, context.account_id
        )
        if current is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(current.role, Action.MEMBER_LIST):
            return problem(FORBIDDEN, headers=NO_STORE)
        after = None if cursor is None else decode_cursor(cursor, binding)
        if cursor is not None and after is None:
            return _invalid_cursor()
        found = await _read_members(session, context.organization_id, after, size + 1)
    page = found[:size]
    last = page[-1] if len(found) > size else None
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return MemberPage(
        items=[_member_item(current.role, row, current.account_id) for row in page],
        next_cursor=None
        if last is None
        else encode_cursor(Position(last.created_at, last.id), binding),
        role=current.role,
        can_invite_roles=[
            role for role in Role if can(current.role, Action.INVITATION_MANAGE, target_role=role)
        ],
    )


@router.get(
    "/api/orgs/{organization_id}/invitations",
    operation_id=INVITATIONS_ENDPOINT,
    response_model=InvitationPage,
    responses={
        200: {
            "description": "A page of the open invitations, newest first.",
            "headers": {
                "Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}}
            },
        },
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED),
    },
)
async def organization_invitation_list(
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
) -> InvitationPage | Response:
    binding = context_hash(INVITATIONS_ENDPOINT, str(context.organization_id))
    size = clamp_page_size(limit)
    now = utc_now()
    async with unit_of_work(engine_of(request)) as session:
        current = await find_organization_context(
            session, context.organization_id, context.account_id
        )
        if current is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        # Any role that may invite someone may see who was invited.
        if not can(current.role, Action.INVITATION_MANAGE, target_role=Role.MEMBER):
            return problem(FORBIDDEN, headers=NO_STORE)
        after = None if cursor is None else decode_cursor(cursor, binding)
        if cursor is not None and after is None:
            return _invalid_cursor()
        found = await _read_invitations(session, context.organization_id, after, size + 1)
    page = found[:size]
    last = page[-1] if len(found) > size else None
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return InvitationPage(
        items=[
            InvitationListItem(
                id=row.id,
                email=row.email,
                role=Role(row.role),
                invited_by=row.invited_by,
                created_at=format_instant(row.created_at),
                expires_at=format_instant(row.expires_at),
                expired=row.expires_at <= now,
                can_manage=can(current.role, Action.INVITATION_MANAGE, target_role=row.role),
            )
            for row in page
        ],
        next_cursor=None
        if last is None
        else encode_cursor(Position(last.created_at, last.id), binding),
    )
