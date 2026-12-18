"""The password reset routes: ask for a link by email, then choose a new password (C02).

`POST /api/auth/password-reset` answers the same `202` whether or not the address has an account
that can reset: the email is the only place a person learns anything. `POST
/api/auth/password-reset/complete` consumes the link, replaces the password, ends every session of
the account and answers `204`; it does not sign the person in.

Each route reads, decides, then writes inside one unit of work (rule 4). The password is hashed
between the two, with no transaction open, and only for a link that is still usable.
"""

import datetime as dt
import logging
from typing import Annotated

from fastapi import Request, Response
from foundation_auth.emails import normalize_email
from foundation_auth.password_policy import password_faults
from foundation_auth.password_reset import (
    PasswordResetAsked,
    PasswordResetCompleted,
    PasswordResetCompletion,
    PasswordResetOutcome,
    complete_password_reset,
    request_password_reset,
    reset_link_is_usable,
)
from foundation_auth.rate_limit import Limited, Operation, Scope
from foundation_auth.sign_up import LinkNotUsable
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.problem_codes import (
    FIELD_INVALID_CHOICE,
    FIELD_INVALID_FORMAT,
    INVALID_LINK,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import FieldError, problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import RollBack, engine_of, unit_of_work
from app.platform.accounts.auth_emails import EmailContext, OutboxEmails
from app.platform.accounts.rate_limiting import count_attempt, too_many_requests
from app.platform.accounts.routes import (
    LANGUAGE_FORMAT,
    MAX_EMAIL_LENGTH,
    TOKEN_FIELD_LENGTH,
    invalid_field,
    password_error,
    password_hashing_of,
    refuse_fields,
)
from app.platform.email.api import is_sendable_address

logger = logging.getLogger(__name__)

# No release flag, like sign-in: resetting needs an account, and only sign-up (behind `sign_up`)
# makes one.
router = api_router()

NO_STORE = {"Cache-Control": "no-store"}


class PasswordResetRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: Annotated[str, Field(max_length=MAX_EMAIL_LENGTH)]
    # The language of the email, one the application offers; the first one by default.
    language: Annotated[str | None, Field(pattern=LANGUAGE_FORMAT, max_length=35)] = None


class PasswordResetCompleteRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # The `token` of the link's fragment, which the page reads and sends here (ADR-0050).
    token: Annotated[str, Field(max_length=TOKEN_FIELD_LENGTH)]
    password: str
    # The language of the notice that the password changed; the first one offered by default.
    language: Annotated[str | None, Field(pattern=LANGUAGE_FORMAT, max_length=35)] = None


def _email_context(settings: Settings, public_url: str) -> EmailContext:
    return EmailContext(
        public_url=public_url,
        application=settings.application_name,
        link_lifetime_seconds=settings.reset_link_lifetime_seconds,
    )


@router.post(
    "/api/auth/password-reset",
    operation_id="auth_password_reset",
    status_code=202,
    response_class=Response,
    responses={
        202: {"description": "A link is on its way if the address can use one."},
        **problem_responses(TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE),
    },
)
async def password_reset(body: PasswordResetRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        logger.error("password reset needs APP_PUBLIC_URL to make the link of its email")
        return problem(SERVICE_UNAVAILABLE)
    address = normalize_email(body.email)
    if address is None or not is_sendable_address(address):
        return refuse_fields(invalid_field("email", FIELD_INVALID_FORMAT.code))
    language = body.language or settings.enabled_locales[0]
    if language not in settings.enabled_locales:
        return refuse_fields(invalid_field("language", FIELD_INVALID_CHOICE.code))
    # Counted and committed before anything is written or queued (ADR-0085). Over the address
    # limit: `429`. Over the email's limit: the usual neutral answer, and no link is made.
    decision = await count_attempt(request, Operation.PASSWORD_RESET, address)
    if isinstance(decision, Response):
        return decision
    if isinstance(decision, Limited):
        if decision.scope is Scope.ADDRESS:
            return too_many_requests(decision)
        return Response(status_code=202, headers=NO_STORE)
    async with unit_of_work(engine_of(request)) as session:
        await request_password_reset(
            session,
            OutboxEmails(_email_context(settings, settings.public_url)),
            PasswordResetAsked(address=address, language=language),
            utc_now(),
            dt.timedelta(seconds=settings.reset_link_lifetime_seconds),
        )
    return Response(status_code=202, headers=NO_STORE)


@router.post(
    "/api/auth/password-reset/complete",
    operation_id="auth_password_reset_complete",
    status_code=204,
    response_class=Response,
    # 400: the link is unknown, used or expired.
    responses={
        204: {"description": "The password is replaced and every session of the account ended."},
        **problem_responses(INVALID_LINK, SERVICE_UNAVAILABLE),
    },
)
async def complete(body: PasswordResetCompleteRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        logger.error("password reset needs APP_PUBLIC_URL to make the notice of its email")
        return problem(SERVICE_UNAVAILABLE)
    errors: list[FieldError] = []
    language = body.language or settings.enabled_locales[0]
    if language not in settings.enabled_locales:
        errors.append(invalid_field("language", FIELD_INVALID_CHOICE.code))
    errors.extend(
        password_error(fault)
        for fault in password_faults(body.password, settings.password_minimum_length)
    )
    if errors:
        return refuse_fields(*errors)

    engine = engine_of(request)
    # First block: only read, so a dead link costs no hash.
    async with unit_of_work(engine) as session:
        refusal = await reset_link_is_usable(session, body.token, utc_now())
    if refusal is not None:
        return answer_for(refusal)
    password_hash = await password_hashing_of(request).hash(body.password)

    outcome: PasswordResetOutcome = LinkNotUsable()
    # Second block: every write together. Only a completed reset commits.
    async with unit_of_work(engine) as session:
        outcome = await complete_password_reset(
            session,
            OutboxEmails(_email_context(settings, settings.public_url)),
            PasswordResetCompletion(
                token_value=body.token,
                password_hash=password_hash,
                language=language,
                request_id=current_request_id.get(),
            ),
            utc_now(),
        )
        if not isinstance(outcome, PasswordResetCompleted):
            raise RollBack
    return answer_for(outcome)


def answer_for(outcome: PasswordResetOutcome) -> Response:
    match outcome:
        case PasswordResetCompleted():
            return Response(status_code=204, headers=NO_STORE)
        case LinkNotUsable():
            return problem(INVALID_LINK)
