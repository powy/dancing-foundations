"""The invitation routes: invite an address, send again, revoke, read a link and accept it (C11).

Under `/api/orgs/{organization_id}/invitations` an owner or an admin invites an address with a
role, sends an invitation again or revokes it. They go through the organization context
(ADR-0054) and ask `can()` (ADR-0045) again in the unit of work, with the role the caller holds
then and the organization's lock taken first (ADR-0069). The email is written to the outbox in
that transaction (ADR-0041), so a failed request sends nothing. Sending is rate-limited by sender
and organization (ADR-0085).

`POST /api/invitations/lookup` and `POST /api/invitations/accept` take the link's token in the
body, never in an address (ADR-0050). Lookup is public: the link is the proof. Accepting needs a
session whose address is the one invited. A link that is unknown, expired, revoked, used, or whose
sender may no longer invite is one `400 invalid_link`: nothing says which.

Each route decides before its first write; the refusals are returned (ADR-0091).
"""

import datetime as dt
import logging
import uuid
from typing import Annotated, assert_never

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.emails import normalize_email
from foundation_auth.rate_limit import Allowed, Limited, Quota, Scope
from foundation_auth.reauthentication import CurrentSession
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import format_instant, utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import NO_STORE, require_session
from app.core.problem_codes import (
    CONFLICT,
    FIELD_INVALID_CHOICE,
    FIELD_INVALID_FORMAT,
    FORBIDDEN,
    IDEMPOTENCY_KEY_IN_PROGRESS,
    IDEMPOTENCY_KEY_REUSED,
    INVALID_LINK,
    NOT_FOUND,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problem_openapi import problem_responses
from app.core.problems import FieldError, build_problem_response, problem
from app.core.rate_limiting import count_quotas, fingerprint_key, too_many_requests
from app.core.request_id import current_request_id
from app.core.unit_of_work import RollBack, engine_of, unit_of_work
from app.platform.audit.api import (
    MEMBERSHIP_INVITATION_ACCEPTED,
    MEMBERSHIP_INVITATION_RESENT,
    MEMBERSHIP_INVITATION_REVOKED,
    MEMBERSHIP_INVITED,
    RoleDetails,
    Target,
    account_actor,
    record_event,
)
from app.platform.email.api import is_sendable_address
from app.platform.idempotency.api import (
    IdempotencyKeyHeader,
    StoredResponse,
    claim_if_keyed,
    fingerprint_of,
    keep_if_keyed,
    parse_key,
)
from app.platform.organizations.context import OrganizationContext, require_organization_context
from app.platform.organizations.invitation_emails import (
    InvitationEmail,
    InvitationEmailContext,
    queue_invitation,
)
from app.platform.organizations.invitations import (
    AlreadyInvited,
    AlreadyMember,
    InvitationAccepted,
    InvitationNotUsable,
    InvitationSeen,
    StoredInvitation,
    WrongAddress,
    accept_invitation,
    lock_open_invitation,
    organization_of_link,
    read_invitation,
    resend_invitation,
    revoke_invitation,
    send_invitation,
)
from app.platform.organizations.permissions import Action, Role, can
from app.platform.organizations.service import (
    lock_organization,
    lock_role,
    read_organization,
)

logger = logging.getLogger(__name__)

# No release flag, like the other organization routes: they need a session, and only sign-up
# (behind `sign_up`) makes an account.
router = api_router()

MAX_EMAIL_LENGTH = 254
# A token is 43 characters; more is never one, and the bound keeps a body small.
MAX_TOKEN_LENGTH = 128
LANGUAGE_FORMAT = r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$"


# An instant written by `format_instant`: RFC 3339, UTC, six fractional digits (ADR-0063).
Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class InvitationCreation(BaseModel):
    """Whom to invite and with which role."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    email: Annotated[str, Field(max_length=MAX_EMAIL_LENGTH)]
    role: Role
    # The language of the email, one the application offers; the first one by default.
    language: Annotated[str | None, Field(pattern=LANGUAGE_FORMAT, max_length=35)] = None


class InvitationLink(BaseModel):
    """The `token` of an invitation link's fragment, which the page reads and sends here."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    token: Annotated[str, Field(max_length=MAX_TOKEN_LENGTH)]


class InvitationResponse(BaseModel):
    """An invitation as its senders see it: never its token."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    email: str
    role: Role
    created_at: Instant
    expires_at: Instant


class InvitationSeenResponse(BaseModel):
    """What a link shows before it is accepted: where, to whom and with which role."""

    model_config = ConfigDict(frozen=True)

    organization_name: str
    email: str
    role: Role
    expires_at: Instant


class MembershipResponse(BaseModel):
    """The place an accepted invitation gave: the organization and the role."""

    model_config = ConfigDict(frozen=True)

    organization_id: uuid.UUID
    role: Role


def _invalid_field(location: str, code: str) -> Response:
    error = FieldError(location=("body", location), code=code, params={})
    return build_problem_response(
        VALIDATION_FAILED, NoParams(), errors=(error,), request_id=current_request_id.get()
    )


def _parse_creation(settings: Settings, body: InvitationCreation) -> tuple[str, str] | Response:
    """The normalized address and the language of the email, or the `422` of the field in error."""
    address = normalize_email(body.email)
    if address is None or not is_sendable_address(address):
        return _invalid_field("email", FIELD_INVALID_FORMAT.code)
    language = body.language or settings.enabled_locales[0]
    if language not in settings.enabled_locales:
        return _invalid_field("language", FIELD_INVALID_CHOICE.code)
    return address, language


def _answer(invitation: StoredInvitation) -> InvitationResponse:
    return InvitationResponse(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        created_at=format_instant(invitation.created_at),
        expires_at=format_instant(invitation.expires_at),
    )


def _email_context(settings: Settings, public_url: str) -> InvitationEmailContext:
    return InvitationEmailContext(
        public_url=public_url,
        application=settings.application_name,
        lifetime_seconds=settings.invitation_lifetime_seconds,
    )


async def _count_sending(request: Request, context: OrganizationContext) -> Response | None:
    """Count one sending against the sender's quota in this organization; a refusal, or `None`."""
    settings: Settings = request.app.state.settings
    secret = settings.rate_limit_secret_bytes()
    if secret is None:
        logger.error(
            "rate limiting needs APP_RATE_LIMIT_SECRET in production: refusing invitations"
        )
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
    window = settings.rate_limit_invitation_window_seconds
    # Per organization, and per sender across all of them: creating organizations multiplies the
    # first, never the second. Sorted by key, so two requests take the counters in one order.
    quotas = sorted(
        (
            Quota(
                fingerprint_key(
                    secret, "invitation", str(context.organization_id), str(context.account_id)
                ),
                Scope.PAIR,
                settings.rate_limit_invitation_max,
                window,
            ),
            Quota(
                fingerprint_key(secret, "invitation-sender", str(context.account_id)),
                Scope.IDENTIFIER,
                settings.rate_limit_invitation_sender_max,
                window,
            ),
        ),
        key=lambda quota: quota.key,
    )
    decision = await count_quotas(request, "invitation", quotas)
    if isinstance(decision, Response):
        return decision
    match decision:
        case Limited():
            return too_many_requests(decision)
        case Allowed():
            return None
        case _:
            assert_never(decision)


def _refusal_before_sending(context: OrganizationContext, role: Role) -> Response | None:
    """The `403` for a caller who may not invite this role, as the dependency read it."""
    if can(context.role, Action.INVITATION_MANAGE, target_role=role):
        return None
    return problem(FORBIDDEN, headers=NO_STORE)


async def _write_invitation(
    request: Request,
    context: OrganizationContext,
    body: InvitationCreation,
    key: uuid.UUID | None,
    parsed: tuple[str, str],
) -> Response:
    """The invitation, its audit event and its email in one transaction, with the key if any."""
    settings: Settings = request.app.state.settings
    public_url = settings.public_url
    if public_url is None:
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
    address, language = parsed
    now = utc_now()
    fingerprint = fingerprint_of(request.method, request.url.path, body.model_dump(mode="json"))
    async with unit_of_work(engine_of(request)) as session:
        # The organization's lock first, then the caller's membership (ADR-0069, lock order).
        if not await lock_organization(session, context.organization_id):
            return problem(NOT_FOUND, headers=NO_STORE)
        role = await lock_role(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.INVITATION_MANAGE, target_role=body.role):
            return problem(FORBIDDEN, headers=NO_STORE)
        organization = await read_organization(session, context.organization_id)
        if organization is None or organization.name is None:
            # Nobody is invited into a personal organization (C11).
            return problem(CONFLICT if organization is not None else NOT_FOUND, headers=NO_STORE)
        # After the permission, so a member removed since the first request cannot replay it.
        claimed = await claim_if_keyed(session, context.account_id, key, fingerprint, now)
        if claimed is not None:
            return claimed
        sent = await send_invitation(
            session,
            context.organization_id,
            context.account_id,
            address,
            body.role,
            language,
            now,
            dt.timedelta(seconds=settings.invitation_lifetime_seconds),
        )
        if isinstance(sent, AlreadyInvited):
            # A refusal keeps nothing, not even the key it took.
            raise RollBack
        # The invitation is the target, never the address: personal data is referenced by
        # identifier (ADR-0077).
        await record_event(
            session,
            MEMBERSHIP_INVITED,
            account_actor(context.account_id),
            context.organization_id,
            Target("invitation", sent.invitation.id),
            RoleDetails(role=body.role.value),
            now,
        )
        await queue_invitation(
            session,
            InvitationEmail(address, language, organization.name, sent.token.value),
            _email_context(settings, public_url),
        )
        content = _answer(sent.invitation).model_dump(mode="json")
        kept = StoredResponse(201, content, dict(NO_STORE))
        await keep_if_keyed(session, context.account_id, key, kept)
    if isinstance(sent, AlreadyInvited):
        return problem(CONFLICT, headers=NO_STORE)
    return JSONResponse(content, status_code=201, headers=NO_STORE)


@router.post(
    "/api/orgs/{organization_id}/invitations",
    operation_id="organization_invitation_create",
    status_code=201,
    response_model=InvitationResponse,
    responses={
        201: {"description": "The invitation, sent by email to the address."},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            CONFLICT,
            TOO_MANY_REQUESTS,
            SERVICE_UNAVAILABLE,
            VALIDATION_FAILED,
            IDEMPOTENCY_KEY_REUSED,
            IDEMPOTENCY_KEY_IN_PROGRESS,
        ),
    },
)
async def organization_invitation_create(
    body: InvitationCreation,
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> Response:
    """Invite an address: `403` beyond the caller's rights, `409` for a personal organization.

    A key sent again returns the first answer and sends no second email (ADR-0068). It still
    counts once more against the sending limit, which is counted before the transaction opens.
    """
    key = parse_key(idempotency_key)
    if isinstance(key, Response):
        return key
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        logger.error("an invitation needs APP_PUBLIC_URL to make the link of its email")
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
    parsed = _parse_creation(settings, body)
    if isinstance(parsed, Response):
        return parsed
    address, language = parsed
    refused = _refusal_before_sending(context, body.role)
    if refused is None:
        refused = await _count_sending(request, context)
    if refused is not None:
        return refused
    return await _write_invitation(
        request,
        context,
        body,
        key,
        parsed=(address, language),
    )


@router.post(
    "/api/orgs/{organization_id}/invitations/{invitation_id}/resend",
    operation_id="organization_invitation_resend",
    response_model=InvitationResponse,
    responses={
        200: {"description": "The invitation, with a new link sent by email; the old one is dead."},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            TOO_MANY_REQUESTS,
            SERVICE_UNAVAILABLE,
            VALIDATION_FAILED,
            IDEMPOTENCY_KEY_REUSED,
            IDEMPOTENCY_KEY_IN_PROGRESS,
        ),
    },
)
async def organization_invitation_resend(
    invitation_id: uuid.UUID,
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> Response:
    """Send an open invitation again, with a new link and a new time.

    A key sent again returns the first answer and sends no further email (ADR-0068).
    """
    key = parse_key(idempotency_key)
    if isinstance(key, Response):
        return key
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        logger.error("an invitation needs APP_PUBLIC_URL to make the link of its email")
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
    refused = await _count_sending(request, context)
    if refused is not None:
        return refused
    now = utc_now()
    fingerprint = fingerprint_of(request.method, request.url.path, None)
    async with unit_of_work(engine_of(request)) as session:
        if not await lock_organization(session, context.organization_id):
            return problem(NOT_FOUND, headers=NO_STORE)
        role = await lock_role(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        invitation = await lock_open_invitation(session, context.organization_id, invitation_id)
        if invitation is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.INVITATION_MANAGE, target_role=invitation.role):
            return problem(FORBIDDEN, headers=NO_STORE)
        organization = await read_organization(session, context.organization_id)
        if organization is None or organization.name is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        claimed = await claim_if_keyed(session, context.account_id, key, fingerprint, now)
        if claimed is not None:
            return claimed
        sent = await resend_invitation(
            session,
            invitation,
            context.account_id,
            now,
            dt.timedelta(seconds=settings.invitation_lifetime_seconds),
        )
        await queue_invitation(
            session,
            InvitationEmail(
                invitation.email, invitation.language, organization.name, sent.token.value
            ),
            _email_context(settings, settings.public_url),
        )
        await record_event(
            session,
            MEMBERSHIP_INVITATION_RESENT,
            account_actor(context.account_id),
            context.organization_id,
            Target("invitation", invitation.id),
            RoleDetails(role=invitation.role.value),
            now,
        )
        content = _answer(sent.invitation).model_dump(mode="json")
        kept = StoredResponse(200, content, dict(NO_STORE))
        await keep_if_keyed(session, context.account_id, key, kept)
    return JSONResponse(content, status_code=200, headers=NO_STORE)


@router.delete(
    "/api/orgs/{organization_id}/invitations/{invitation_id}",
    operation_id="organization_invitation_revoke",
    status_code=204,
    response_class=Response,
    responses={
        204: {"description": "The invitation is revoked: its link no longer works."},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN),
    },
)
async def organization_invitation_revoke(
    invitation_id: uuid.UUID,
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
) -> Response:
    """Revoke an open invitation; one already used, revoked or unknown is a `404`."""
    async with unit_of_work(engine_of(request)) as session:
        if not await lock_organization(session, context.organization_id):
            return problem(NOT_FOUND, headers=NO_STORE)
        role = await lock_role(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        invitation = await lock_open_invitation(session, context.organization_id, invitation_id)
        if invitation is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.INVITATION_MANAGE, target_role=invitation.role):
            return problem(FORBIDDEN, headers=NO_STORE)
        now = utc_now()
        await revoke_invitation(session, invitation, now)
        await record_event(
            session,
            MEMBERSHIP_INVITATION_REVOKED,
            account_actor(context.account_id),
            context.organization_id,
            Target("invitation", invitation.id),
            RoleDetails(role=invitation.role.value),
            now,
        )
    return Response(status_code=204, headers=NO_STORE)


@router.post(
    "/api/invitations/lookup",
    operation_id="invitation_lookup",
    response_model=InvitationSeenResponse,
    responses={
        200: {"description": "The organization, the address and the role the link offers."},
        **problem_responses(INVALID_LINK),
    },
)
async def invitation_lookup(
    body: InvitationLink, request: Request, response: Response
) -> InvitationSeenResponse | Response:
    """Show what a link offers, to anyone who holds it; nothing changes."""
    async with unit_of_work(engine_of(request)) as session:
        seen = await read_invitation(session, body.token, utc_now())
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    match seen:
        case InvitationSeen():
            return InvitationSeenResponse(
                organization_name=seen.organization_name,
                email=seen.email,
                role=seen.role,
                expires_at=format_instant(seen.expires_at),
            )
        case InvitationNotUsable():
            return problem(INVALID_LINK, headers=NO_STORE)
        case _:
            assert_never(seen)


@router.post(
    "/api/invitations/accept",
    operation_id="invitation_accept",
    response_model=MembershipResponse,
    responses={
        200: {"description": "The account is a member of the organization, with the role."},
        # 400: the link cannot be used. 403: the account's address is not the one invited.
        # 409: the account already belongs to the organization.
        **problem_responses(UNAUTHENTICATED, INVALID_LINK, FORBIDDEN, CONFLICT),
    },
)
async def invitation_accept(
    body: InvitationLink,
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> MembershipResponse | Response:
    """Accept an invitation, once, with the account whose address it names."""
    async with unit_of_work(engine_of(request)) as session:
        organization_id = await organization_of_link(session, body.token)
        if organization_id is None:
            return problem(INVALID_LINK, headers=NO_STORE)
        # The organization's lock first (ADR-0069): the sender's removal or demotion waits or has
        # been seen, so an invitation never outlives its sender's right to invite.
        if not await lock_organization(session, organization_id):
            return problem(INVALID_LINK, headers=NO_STORE)
        now = utc_now()
        accepted = await accept_invitation(session, body.token, current.account_id, now)
        if isinstance(accepted, InvitationAccepted):
            await record_event(
                session,
                MEMBERSHIP_INVITATION_ACCEPTED,
                account_actor(current.account_id),
                accepted.organization_id,
                Target("invitation", accepted.invitation_id),
                RoleDetails(role=accepted.role.value),
                now,
            )
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    match accepted:
        case InvitationAccepted():
            return MembershipResponse(organization_id=accepted.organization_id, role=accepted.role)
        case InvitationNotUsable():
            return problem(INVALID_LINK, headers=NO_STORE)
        case WrongAddress():
            return problem(FORBIDDEN, headers=NO_STORE)
        case AlreadyMember():
            return problem(CONFLICT, headers=NO_STORE)
        case _:
            assert_never(accepted)
