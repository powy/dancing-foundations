"""The organization routes: create one, read it, rename it (C11).

`POST /api/orgs` makes a team organization whose owner is the signed-in account, unless the account
belongs to as many as `APP_MAX_ORGANIZATIONS_PER_ACCOUNT` allows (`409`); it takes an optional
`Idempotency-Key` (ADR-0068). `GET` and `PATCH`
on `/api/orgs/{organization_id}` go through the organization context (ADR-0054), so a non-member
and an unknown organization both get the same `404`. A rename needs the right to rename
(`can()`, ADR-0045), asked again in the unit of work with a shared lock on the caller's membership
(ADR-0047), and the version read, sent in `If-Match` (ADR-0067): `428` without it, `412` when the
name changed since. The personal organization has no name to change: its rename is a `409`.

`PATCH /api/orgs/{organization_id}/members/{account_id}` changes a member's role. Several owners are
allowed; the organization's row is locked first (ADR-0069), so two changes that would each leave
the other owner alone cannot both pass: the second sees one owner and is a `409`.

`DELETE /api/orgs/{organization_id}/members/{account_id}` removes a member and
`POST /api/orgs/{organization_id}/leave` leaves; both take the same lock, apply the same last-owner
rule (`409`) and refuse the personal organization (`409`). The last member leaving, who is then the
only owner, deletes the organization with what it holds instead (C11). Access ends with the row, since the
membership is read again on every request (ADR-0044).

`POST /api/orgs/{organization_id}/delete` deletes the organization with its memberships and
invitations: an owner only, after a recent proof of identity (declared after the context, so a
non-member still gets `404`) and with the organization's name typed. It takes the same lock first.

Each route decides before its first write; the refusals are returned (ADR-0091, rule 4).
"""

import datetime as dt
import uuid
from typing import Annotated, Any, assert_never

from fastapi import Depends, Header, Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.reauthentication import CurrentSession
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.conditional import NoIfMatch, etag_of, parse_if_match
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import (
    NO_STORE,
    is_recently_authenticated,
    require_recent_authentication,
    require_session,
)
from app.core.problem_codes import (
    CONFLICT,
    FIELD_INVALID_CHOICE,
    FORBIDDEN,
    IDEMPOTENCY_KEY_IN_PROGRESS,
    IDEMPOTENCY_KEY_REUSED,
    NOT_FOUND,
    ORGANIZATION_LIMIT_REACHED,
    PRECONDITION_FAILED,
    PRECONDITION_REQUIRED,
    REAUTHENTICATION_REQUIRED,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problem_openapi import problem_responses
from app.core.problems import FieldError, build_problem_response, problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import RollBack, engine_of, unit_of_work
from app.platform.audit.api import (
    MEMBERSHIP_LEFT,
    MEMBERSHIP_REMOVED,
    MEMBERSHIP_ROLE_CHANGED,
    ORGANIZATION_CREATED,
    ORGANIZATION_DELETED,
    ORGANIZATION_RENAMED,
    NoDetails,
    RoleChangeDetails,
    RoleDetails,
    Target,
    account_actor,
    record_event,
)
from app.platform.idempotency.api import (
    IdempotencyKeyHeader,
    StoredResponse,
    claim_if_keyed,
    fingerprint_of,
    keep_if_keyed,
    parse_key,
)
from app.platform.organizations.context import OrganizationContext, require_organization_context
from app.platform.organizations.permissions import Action, Role, can
from app.platform.organizations.service import (
    LastOwnerRequired,
    MemberRemoved,
    MemberRoleChanged,
    OrganizationDeleted,
    OrganizationLimitReached,
    OrganizationRenamed,
    OrganizationVersionChanged,
    StoredMember,
    StoredOrganization,
    change_member_role,
    create_organization_within_limit,
    delete_organization,
    lock_member,
    lock_organization,
    lock_organization_and_role,
    lock_role,
    member_count,
    read_organization,
    remove_member,
    rename_organization,
)

MAX_NAME_LENGTH = 100

# No release flag: creating an organization needs a session, and only sign-up (behind `sign_up`)
# makes an account.
router = api_router()

# A name is what a person typed, without the spaces around it, and never empty.
OrganizationName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NAME_LENGTH)
]


class OrganizationCreation(BaseModel):
    """What a person gives to create an organization: its name."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: OrganizationName


def _without_defaults(schema: dict[str, Any]) -> None:
    """Drop the `default` Pydantic writes for an optional field: a left-out field is unchanged."""
    for property_schema in schema.get("properties", {}).values():
        property_schema.pop("default", None)


class OrganizationChange(BaseModel):
    """A request to change an organization: only the fields it names (ADR-0062).

    The name cannot be cleared: a team organization always has one.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", json_schema_extra=_without_defaults)

    name: OrganizationName | None = None

    @field_validator("name")
    @classmethod
    def _name_is_not_cleared(cls, value: object) -> object:
        if value is None:
            message = "the name cannot be cleared"
            raise ValueError(message)
        return value


class OrganizationResponse(BaseModel):
    """An organization as the caller sees it: its name is `null` for a personal one."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    name: str | None
    is_personal: bool
    # The role the caller holds in it.
    role: Role
    # The version the organization is at, to send back in `If-Match` (also the `ETag`).
    version: int


_VERSION_HEADERS = {
    "ETag": {
        "description": "The version of the organization, a quoted tag; sent back in `If-Match`.",
        "schema": {"type": "string"},
    },
    "Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}},
}


def _body(stored: StoredOrganization, role: Role) -> OrganizationResponse:
    return OrganizationResponse(
        id=stored.id,
        name=stored.name,
        is_personal=stored.is_personal,
        role=role,
        version=stored.version,
    )


def _answer(response: Response, stored: StoredOrganization, role: Role) -> OrganizationResponse:
    response.headers["ETag"] = etag_of(stored.version)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return _body(stored, role)


@router.post(
    "/api/orgs",
    operation_id="organization_create",
    status_code=201,
    response_model=OrganizationResponse,
    responses={
        201: {
            "description": "The organization, with the caller as its owner.",
            "headers": {
                **_VERSION_HEADERS,
                "Location": {
                    "description": "The address of the organization.",
                    "schema": {"type": "string"},
                },
            },
        },
        **problem_responses(
            UNAUTHENTICATED,
            VALIDATION_FAILED,
            ORGANIZATION_LIMIT_REACHED,
            IDEMPOTENCY_KEY_REUSED,
            IDEMPOTENCY_KEY_IN_PROGRESS,
        ),
    },
)
async def organization_create(
    body: OrganizationCreation,
    request: Request,
    current: Annotated[CurrentSession, Depends(require_session)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> Response:
    """Create an organization: `409` at the account's limit; a key sent again replays the answer."""
    key = parse_key(idempotency_key)
    if isinstance(key, Response):
        return key
    settings: Settings = request.app.state.settings
    fingerprint = fingerprint_of(request.method, request.url.path, body.model_dump(mode="json"))
    now = utc_now()
    limit_refusal = problem(ORGANIZATION_LIMIT_REACHED, headers=NO_STORE)
    async with unit_of_work(engine_of(request)) as session:
        # The claim comes first, so a request sent again gets its first answer even when the
        # account has reached its limit since. A refusal below rolls it back with everything.
        claimed = await claim_if_keyed(session, current.account_id, key, fingerprint, now)
        if claimed is not None:
            return claimed
        created = await create_organization_within_limit(
            session, current.account_id, body.name, now, settings.max_organizations_per_account
        )
        if isinstance(created, OrganizationLimitReached):
            raise RollBack
        await record_event(
            session,
            ORGANIZATION_CREATED,
            account_actor(current.account_id),
            created.id,
            Target("organization", created.id),
            NoDetails(),
            now,
        )
        content = _body(created, Role.OWNER).model_dump(mode="json")
        headers = {
            "Location": f"/api/orgs/{created.id}",
            "ETag": etag_of(created.version),
            **NO_STORE,
        }
        # The answer is kept in the transaction of the creation: both stand or neither does.
        await keep_if_keyed(session, current.account_id, key, StoredResponse(201, content, headers))
    if isinstance(created, OrganizationLimitReached):
        return limit_refusal
    return JSONResponse(content, status_code=201, headers=headers)


@router.get(
    "/api/orgs/{organization_id}",
    operation_id="organization_get",
    response_model=OrganizationResponse,
    responses={
        200: {"description": "The organization and its version.", "headers": _VERSION_HEADERS},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN),
    },
)
async def organization_get(
    request: Request,
    response: Response,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
) -> OrganizationResponse | Response:
    if not can(context.role, Action.ORGANIZATION_VIEW):
        return problem(FORBIDDEN, headers=NO_STORE)
    async with unit_of_work(engine_of(request)) as session:
        stored = await read_organization(session, context.organization_id)
    if stored is None:
        return problem(NOT_FOUND, headers=NO_STORE)
    return _answer(response, stored, context.role)


async def _rename_and_record(
    session: AsyncSession,
    stored: StoredOrganization,
    name: str,
    account_id: uuid.UUID,
    now: dt.datetime,
) -> OrganizationRenamed | OrganizationVersionChanged:
    """Rename in the caller's transaction and record it when the name was written."""
    renamed = await rename_organization(session, stored.id, name, stored.version, now)
    if isinstance(renamed, OrganizationRenamed):
        await record_event(
            session,
            ORGANIZATION_RENAMED,
            account_actor(account_id),
            stored.id,
            Target("organization", stored.id),
            NoDetails(),
            now,
        )
    return renamed


@router.patch(
    "/api/orgs/{organization_id}",
    operation_id="organization_update",
    response_model=OrganizationResponse,
    responses={
        200: {"description": "The organization after the change.", "headers": _VERSION_HEADERS},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            CONFLICT,
            PRECONDITION_FAILED,
            PRECONDITION_REQUIRED,
        ),
    },
)
async def organization_update(
    body: OrganizationChange,
    request: Request,
    response: Response,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    if_match: Annotated[
        str | None,
        Header(
            description="The version read with the organization; required.",
            alias="If-Match",
        ),
    ] = None,
) -> OrganizationResponse | Response:
    tags = parse_if_match(if_match)
    if isinstance(tags, NoIfMatch):
        return problem(PRECONDITION_REQUIRED, headers=NO_STORE)
    async with unit_of_work(engine_of(request)) as session:
        # The organization's lock first, as every route that can end a membership takes it
        # (ADR-0069): a rename waiting for the row while holding a membership lock could meet a
        # removal that holds the row and waits for that membership.
        # The membership may have changed since the dependency read it: ask again, under a lock.
        role = await lock_organization_and_role(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.ORGANIZATION_RENAME):
            return problem(FORBIDDEN, headers=NO_STORE)
        stored = await read_organization(session, context.organization_id)
        if stored is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if stored.is_personal:
            return problem(CONFLICT, headers=NO_STORE)
        # An early exit: the statement of `rename_organization` is the guard that decides a race.
        if stored.version not in tags.versions:
            return problem(PRECONDITION_FAILED, headers=NO_STORE)
        if body.name is None:
            # Nothing is named, so nothing changes: no write, no new version.
            return _answer(response, stored, role)
        renamed = await _rename_and_record(
            session, stored, body.name, context.account_id, utc_now()
        )
    match renamed:
        case OrganizationRenamed(organization=organization):
            return _answer(response, organization, role)
        case OrganizationVersionChanged():
            return problem(PRECONDITION_FAILED, headers=NO_STORE)
        case _:
            assert_never(renamed)


class MemberRoleChange(BaseModel):
    """The role a member is to hold."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Role


class MemberResponse(BaseModel):
    """A member: the account that holds the place and its role."""

    model_config = ConfigDict(frozen=True)

    account_id: uuid.UUID
    role: Role


@router.patch(
    "/api/orgs/{organization_id}/members/{account_id}",
    operation_id="organization_member_update",
    response_model=MemberResponse,
    responses={
        200: {"description": "The member with the role it holds now."},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, CONFLICT),
    },
)
async def organization_member_update(
    account_id: uuid.UUID,
    body: MemberRoleChange,
    request: Request,
    response: Response,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
) -> MemberResponse | Response:
    """Change a member's role: `403` beyond the caller's rights, `409` for the last owner (C11)."""
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    async with unit_of_work(engine_of(request)) as session:
        # The organization's lock first, then the caller's membership (ADR-0069, lock order).
        if not await lock_organization(session, context.organization_id):
            return problem(NOT_FOUND, headers=NO_STORE)
        role = await lock_role(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        member = await lock_member(session, context.organization_id, account_id)
        if member is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.MEMBER_CHANGE_ROLE, target_role=member.role, new_role=body.role):
            return problem(FORBIDDEN, headers=NO_STORE)
        changed = await change_member_role(session, context.organization_id, member, body.role)
        # Asking for the role already held writes nothing, so it records nothing.
        if isinstance(changed, MemberRoleChanged) and member.role is not body.role:
            await record_event(
                session,
                MEMBERSHIP_ROLE_CHANGED,
                account_actor(context.account_id),
                context.organization_id,
                Target("account", member.account_id),
                RoleChangeDetails(previous_role=member.role.value, role=body.role.value),
                utc_now(),
            )
    match changed:
        case MemberRoleChanged(member=updated):
            return MemberResponse(account_id=updated.account_id, role=updated.role)
        case LastOwnerRequired():
            return problem(CONFLICT, headers=NO_STORE)
        case _:
            assert_never(changed)


def _name_refusal() -> Response:
    """The `422` on the field `name`: the organization's name was not typed as it is written."""
    error = FieldError(location=("body", "name"), code=FIELD_INVALID_CHOICE.code, params={})
    return build_problem_response(
        VALIDATION_FAILED,
        NoParams(),
        errors=(error,),
        request_id=current_request_id.get(),
        headers=NO_STORE,
    )


async def _last_member_refusal(  # noqa: PLR0913 - what the check needs, each used once
    request: Request,
    session: AsyncSession,
    context: OrganizationContext,
    stored: StoredOrganization,
    *,
    leaving: bool,
    current: CurrentSession,
    confirmation: str | None,
) -> Response | None:
    """The refusal for a last member who leaves without what a deletion asks: a recent proof of
    identity (`403`) and the organization's name typed (`422`). Nothing for anyone else.

    The proof is read from the session the dependency already read: no second connection is taken
    while the organization's lock is held, and the refusal is returned, not raised (ADR-0091).
    """
    if not leaving or await member_count(session, context.organization_id) != 1:
        return None
    settings: Settings = request.app.state.settings
    if not is_recently_authenticated(settings, current, utc_now()):
        return problem(REAUTHENTICATION_REQUIRED, headers=NO_STORE)
    if confirmation is None or confirmation.strip() != stored.name:
        return _name_refusal()
    return None


async def _delete_empty_organization(
    request: Request, session: AsyncSession, context: OrganizationContext, member: StoredMember
) -> None:
    """Record the departure of the last member, then delete the organization they leave empty.

    The departure is recorded first and the deletion second, both in the caller's transaction.
    """
    now = utc_now()
    await record_event(
        session,
        MEMBERSHIP_LEFT,
        account_actor(context.account_id),
        context.organization_id,
        Target("account", member.account_id),
        RoleDetails(role=member.role.value),
        now,
    )
    await delete_organization(
        session, context.organization_id, request.app.state.organization_cleanups
    )
    await record_event(
        session,
        ORGANIZATION_DELETED,
        account_actor(context.account_id),
        context.organization_id,
        Target("organization", context.organization_id),
        NoDetails(),
        now,
    )


def _may_end(role: Role, member: StoredMember, *, leaving: bool) -> bool:
    """Whether the caller may leave, or may remove this member, with the role held now."""
    if leaving:
        return can(role, Action.MEMBER_LEAVE)
    return can(role, Action.MEMBER_REMOVE, target_role=member.role)


async def _end_and_record(
    request: Request,
    session: AsyncSession,
    context: OrganizationContext,
    member: StoredMember,
    *,
    leaving: bool,
) -> MemberRemoved | LastOwnerRequired:
    """Take the member out and record it; the last member leaving deletes the organization (C11).

    The organization's lock is held, so nobody joins between the count and the deletion.
    """
    if leaving and await member_count(session, context.organization_id) == 1:
        await _delete_empty_organization(request, session, context, member)
        return MemberRemoved()
    removed = await remove_member(session, context.organization_id, member)
    if isinstance(removed, MemberRemoved):
        await record_event(
            session,
            MEMBERSHIP_LEFT if leaving else MEMBERSHIP_REMOVED,
            account_actor(context.account_id),
            context.organization_id,
            Target("account", member.account_id),
            RoleDetails(role=member.role.value),
            utc_now(),
        )
    return removed


async def _end_membership(
    request: Request,
    context: OrganizationContext,
    account_id: uuid.UUID,
    current: CurrentSession,
    confirmation: str | None = None,
) -> Response:
    """Delete `account_id`'s membership for the caller: leaving when it is their own, else removal.

    The organization's lock first, then the caller's membership, then the target's (ADR-0069).
    """
    leaving = account_id == context.account_id
    async with unit_of_work(engine_of(request)) as session:
        if not await lock_organization(session, context.organization_id):
            return problem(NOT_FOUND, headers=NO_STORE)
        role = await lock_role(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        member = await lock_member(session, context.organization_id, account_id)
        if member is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not _may_end(role, member, leaving=leaving):
            return problem(FORBIDDEN, headers=NO_STORE)
        stored = await read_organization(session, context.organization_id)
        if stored is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if stored.is_personal:
            # Nobody leaves or is removed from a personal organization: it goes with its account.
            return problem(CONFLICT, headers=NO_STORE)
        # The last member leaving deletes everything: as for a deletion, a recent proof of
        # identity and the name typed (C11).
        refusal = await _last_member_refusal(
            request,
            session,
            context,
            stored,
            leaving=leaving,
            current=current,
            confirmation=confirmation,
        )
        if refusal is not None:
            return refusal
        removed = await _end_and_record(request, session, context, member, leaving=leaving)
    match removed:
        case MemberRemoved():
            return Response(status_code=204, headers=NO_STORE)
        case LastOwnerRequired():
            return problem(CONFLICT, headers=NO_STORE)
        case _:
            assert_never(removed)


@router.delete(
    "/api/orgs/{organization_id}/members/{account_id}",
    operation_id="organization_member_remove",
    status_code=204,
    response_class=Response,
    responses={
        204: {"description": "The member has no place in the organization any more."},
        # 403 `reauthentication_required` and 422 on `name`: removing oneself as the last member,
        # which is leaving and would delete the organization (CONF-ORG-011).
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            CONFLICT,
            REAUTHENTICATION_REQUIRED,
            VALIDATION_FAILED,
        ),
    },
)
async def organization_member_remove(
    account_id: uuid.UUID,
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    current: Annotated[CurrentSession, Depends(require_session)],
) -> Response:
    """Remove a member: an owner any, an admin a member or an admin; the last owner stays (C11)."""
    return await _end_membership(request, context, account_id, current)


class OrganizationLeaving(BaseModel):
    """What the last member of an organization adds to leave it: the name, typed to confirm."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Annotated[str, StringConstraints(max_length=MAX_NAME_LENGTH * 4)]


@router.post(
    "/api/orgs/{organization_id}/leave",
    operation_id="organization_leave",
    status_code=204,
    response_class=Response,
    responses={
        204: {"description": "The caller has no place in the organization any more."},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            CONFLICT,
            VALIDATION_FAILED,
            REAUTHENTICATION_REQUIRED,
        ),
    },
)
async def organization_leave(
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    current: Annotated[CurrentSession, Depends(require_session)],
    body: OrganizationLeaving | None = None,
) -> Response:
    """Leave the organization: any member may, except the last owner and from a personal one.

    The last member leaving deletes the organization, so they send its `name` as for a deletion:
    without it, or with another, the answer is `422` on `name` and nothing changes; a proof of identity
    older than `APP_REAUTHENTICATION_MAX_AGE_SECONDS` is `403 reauthentication_required`.
    """
    confirmation = None if body is None else body.name
    return await _end_membership(request, context, context.account_id, current, confirmation)


class OrganizationDeletion(BaseModel):
    """The confirmation of a deletion: the organization's name, typed as it is written."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Annotated[str, StringConstraints(max_length=MAX_NAME_LENGTH * 4)]


@router.post(
    "/api/orgs/{organization_id}/delete",
    operation_id="organization_delete",
    status_code=204,
    response_class=Response,
    # 403: no right to delete, or the session's last proof of identity is too old (ADR-0070).
    responses={
        204: {"description": "The organization and everything in it no longer exist."},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            CONFLICT,
            REAUTHENTICATION_REQUIRED,
            VALIDATION_FAILED,
        ),
    },
)
async def organization_delete(
    body: OrganizationDeletion,
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    _recent: Annotated[CurrentSession, Depends(require_recent_authentication)],
) -> Response:
    """Delete an organization with all its data: owners only, with a recent proof and its name.

    The personal organization goes with its account, never alone: `409`. A name that is not the
    organization's is a `422` on the field `name`, and nothing is deleted (C11).
    """
    async with unit_of_work(engine_of(request)) as session:
        # The organization's lock first, as every route that ends memberships takes it (ADR-0069):
        # an invitation accepted at the same moment waits, then finds no organization.
        role = await lock_organization_and_role(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.ORGANIZATION_DELETE):
            return problem(FORBIDDEN, headers=NO_STORE)
        stored = await read_organization(session, context.organization_id)
        if stored is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if stored.is_personal:
            return problem(CONFLICT, headers=NO_STORE)
        if body.name.strip() != stored.name:
            return _name_refusal()
        # What the features hold for the organization goes first: the application hands the
        # cleanups over at assembly, since this module cannot import a feature.
        deleted = await delete_organization(
            session, context.organization_id, request.app.state.organization_cleanups
        )
        # The event outlives the organization: it holds no reference to it (ADR-0077, point 2).
        await record_event(
            session,
            ORGANIZATION_DELETED,
            account_actor(context.account_id),
            context.organization_id,
            Target("organization", context.organization_id),
            NoDetails(),
            utc_now(),
        )
    match deleted:
        case OrganizationDeleted():
            return Response(status_code=204, headers=NO_STORE)
        case _:
            assert_never(deleted)
