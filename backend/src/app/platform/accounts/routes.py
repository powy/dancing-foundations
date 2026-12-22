"""The sign-up routes: ask for a link by email, then complete with a password and the terms (C02, C09).

`POST /api/auth/sign-up` answers the same `202` whether or not the address has an account: the
email is where the person learns which. `POST /api/auth/sign-up/complete` consumes the link, creates
the account with its password, records the terms and signs the person in with the session cookie.

Completing also gives the account its profile and its personal organization, in the same
transaction (ADR-0044, ADR-0072).

Each route reads, decides, then writes inside one unit of work (rule 4). The password is hashed
between the two, with no transaction open, and only for a link that is still usable, so nobody can
make the server hash for the price of a made-up token.
"""

import datetime as dt
import logging
import uuid
from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.emails import normalize_email
from foundation_auth.password_policy import (
    PasswordFault,
    PasswordTooCommon,
    PasswordTooLong,
    PasswordTooShort,
    password_faults,
)
from foundation_auth.passwords import PasswordHashing
from foundation_auth.rate_limit import Limited, Operation, Scope
from foundation_auth.sessions import set_cookie_header
from foundation_auth.sign_up import (
    AddressTaken,
    LinkNotUsable,
    SignUpAsked,
    SignUpCompleted,
    SignUpCompletion,
    SignUpOutcome,
    complete_sign_up,
    link_is_usable,
    request_sign_up,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.flags import SIGN_UP, require_flag
from app.core.problem_codes import (
    CONFLICT,
    FIELD_INVALID_CHOICE,
    FIELD_INVALID_FORMAT,
    FIELD_PASSWORD_TOO_COMMON,
    FIELD_STRING_TOO_LONG,
    FIELD_STRING_TOO_SHORT,
    INVALID_LINK,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problem_openapi import problem_responses
from app.core.problems import FieldError, build_problem_response, problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import RollBack, engine_of, unit_of_work
from app.platform.accounts.auth_emails import EmailContext, OutboxEmails
from app.platform.accounts.profiles import create_profile
from app.platform.accounts.rate_limiting import count_attempt, too_many_requests
from app.platform.accounts.terms import is_current_version, record_acceptance
from app.platform.email.api import is_sendable_address
from app.platform.organizations.api import create_personal_organization

logger = logging.getLogger(__name__)

# FLAG-CLEANUP(sign_up): drop the dependency, and the flag, once sign-up is complete.
router = api_router(dependencies=[Depends(require_flag(SIGN_UP))])

MAX_EMAIL_LENGTH = 320
LANGUAGE_FORMAT = r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$"
TOKEN_FIELD_LENGTH = 1024


class SignUpRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: Annotated[str, Field(max_length=MAX_EMAIL_LENGTH)]
    # The language of the email, one the application offers; the first one by default.
    language: Annotated[str | None, Field(pattern=LANGUAGE_FORMAT, max_length=35)] = None


class SignUpCompleteRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # The `token` of the link's fragment, which the page reads and sends here (ADR-0050).
    token: Annotated[str, Field(max_length=TOKEN_FIELD_LENGTH)]
    password: str
    # The version of the terms the person was shown and accepted (C09).
    terms_version: Annotated[str, Field(max_length=64)]


class ProviderSignUpCompleteRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # The `token` of the link's fragment, which the page reads and sends here (ADR-0050).
    token: Annotated[str, Field(max_length=TOKEN_FIELD_LENGTH)]
    # The version of the terms the person was shown and accepted (C09).
    terms_version: Annotated[str, Field(max_length=64)]


class AccountCreated(BaseModel):
    model_config = ConfigDict(frozen=True)

    account_id: str
    email: str


def invalid_field(location: str, code: str, **params: int | float) -> FieldError:
    return FieldError(location=("body", location), code=code, params=params)


def refuse_fields(*errors: FieldError) -> Response:
    """A `422` with one entry per field in error: a business refusal, returned (ADR-0091)."""
    return build_problem_response(
        VALIDATION_FAILED, NoParams(), errors=errors, request_id=current_request_id.get()
    )


def password_error(fault: PasswordFault) -> FieldError:
    match fault:
        case PasswordTooShort(minimum=minimum):
            return invalid_field("password", FIELD_STRING_TOO_SHORT.code, min_length=minimum)
        case PasswordTooLong(maximum=maximum):
            return invalid_field("password", FIELD_STRING_TOO_LONG.code, max_length=maximum)
        case PasswordTooCommon():
            return invalid_field("password", FIELD_PASSWORD_TOO_COMMON.code)


def email_context(settings: Settings, public_url: str) -> EmailContext:
    return EmailContext(
        public_url=public_url,
        application=settings.application_name,
        link_lifetime_seconds=settings.sign_up_link_lifetime_seconds,
    )


def password_hashing_of(request: Request) -> PasswordHashing:
    """The hashing of this process, made at start and closed with the application."""
    hashing: PasswordHashing = request.app.state.password_hashing
    return hashing


@router.post(
    "/api/auth/sign-up",
    operation_id="auth_sign_up",
    status_code=202,
    response_class=Response,
    responses={
        202: {"description": "A link is on its way if the address can use one."},
        **problem_responses(TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE),
    },
)
async def sign_up(body: SignUpRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        logger.error("sign-up needs APP_PUBLIC_URL to make the link of its email")
        return problem(SERVICE_UNAVAILABLE)
    address = normalize_email(body.email)
    if address is None or not is_sendable_address(address):
        return refuse_fields(invalid_field("email", FIELD_INVALID_FORMAT.code))
    language = body.language or settings.enabled_locales[0]
    if language not in settings.enabled_locales:
        return refuse_fields(invalid_field("language", FIELD_INVALID_CHOICE.code))
    # Every request that would send an email is counted and committed first (ADR-0085). Over the
    # address limit it is refused; over the email's limit it gets the usual neutral answer and
    # nothing is sent, so the answer never tells whether the address has an account.
    decision = await count_attempt(request, Operation.SIGN_UP, address)
    if isinstance(decision, Response):
        return decision
    if isinstance(decision, Limited):
        if decision.scope is Scope.ADDRESS:
            return too_many_requests(decision)
        return Response(status_code=202, headers={"Cache-Control": "no-store"})
    async with unit_of_work(engine_of(request)) as session:
        await request_sign_up(
            session,
            OutboxEmails(email_context(settings, settings.public_url)),
            SignUpAsked(address=address, language=language),
            utc_now(),
            dt.timedelta(seconds=settings.sign_up_link_lifetime_seconds),
        )
    return Response(status_code=202, headers={"Cache-Control": "no-store"})


@router.post(
    "/api/auth/sign-up/complete",
    operation_id="auth_sign_up_complete",
    status_code=201,
    response_model=AccountCreated,
    # 400: the link is unknown, used or expired; 409: an account with the address appeared since
    # the link was sent.
    responses=problem_responses(INVALID_LINK, CONFLICT),
)
async def complete(body: SignUpCompleteRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    errors: list[FieldError] = []
    if not is_current_version(body.terms_version, settings.terms_version):
        errors.append(invalid_field("terms_version", FIELD_INVALID_CHOICE.code))
    errors.extend(
        password_error(fault)
        for fault in password_faults(body.password, settings.password_minimum_length)
    )
    if errors:
        return refuse_fields(*errors)

    engine = engine_of(request)
    # First block: only read, so a dead link costs no hash.
    async with unit_of_work(engine) as session:
        refusal = await link_is_usable(session, body.token, utc_now())
    if refusal is not None:
        return answer_for(refusal, settings, utc_now())
    password_hash = await password_hashing_of(request).hash(body.password)

    now = utc_now()
    outcome: SignUpOutcome = LinkNotUsable()

    async def on_account_created(
        on: AsyncSession, account_id: uuid.UUID, created_at: dt.datetime
    ) -> None:
        await record_acceptance(on, account_id, settings.terms_version, created_at)
        await create_profile(on, account_id, created_at)
        await create_personal_organization(on, account_id, created_at)

    # Second block: every write together. Only a completed sign-up commits.
    async with unit_of_work(engine) as session:
        outcome = await complete_sign_up(
            session,
            SignUpCompletion(
                token_value=body.token,
                password_hash=password_hash,
                request_id=current_request_id.get(),
            ),
            now,
            settings.session_lifetimes(),
            on_account_created,
        )
        if not isinstance(outcome, SignUpCompleted):
            raise RollBack
    return answer_for(outcome, settings, now)


def answer_for(outcome: SignUpOutcome, settings: Settings, now: dt.datetime) -> Response:
    match outcome:
        case SignUpCompleted():
            max_age = int((outcome.session_expires_at - now).total_seconds())
            created = AccountCreated(account_id=str(outcome.account_id), email=outcome.email)
            return JSONResponse(
                created.model_dump(),
                status_code=201,
                headers={
                    "Set-Cookie": set_cookie_header(
                        settings.session_cookie(), outcome.session_token.value, max_age
                    ),
                    "Cache-Control": "no-store",
                },
            )
        case LinkNotUsable():
            return problem(INVALID_LINK)
        case AddressTaken():
            return problem(CONFLICT)
