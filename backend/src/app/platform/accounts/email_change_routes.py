"""The email change routes: ask for a new address, then confirm it from that address (C02).

`POST /api/auth/email-change` needs a session whose proof of identity is recent (ADR-0070) and
answers the same `202` whether or not the address can be used: the emails are the only place a
person learns anything. Its requests are limited per account (`429`) and per new address (the same
`202`, and nothing sent; ADR-0085). `POST /api/auth/email-change/complete` consumes the link sent
to the new address, sets it on the account, tells the former address and answers `204`. The
account's address changes only there. It needs no session, but a bearer session of the account
that confirms is kept while the account's others end (ADR-0107).

Each route reads, decides, then writes inside one unit of work (rule 4); a request is counted in
one of its own before that.
"""

import datetime as dt
import logging
from typing import Annotated

from fastapi import Depends, Request, Response
from foundation_auth.email_change import (
    ConfirmingBearer,
    EmailChangeAsked,
    EmailChangeCompletion,
    EmailChanged,
    EmailChangeOutcome,
    complete_email_change,
    request_email_change,
)
from foundation_auth.emails import normalize_email
from foundation_auth.rate_limit import Limited, Scope
from foundation_auth.reauthentication import CurrentSession
from foundation_auth.sessions import BEARER_TRANSPORT
from foundation_auth.sign_up import AddressTaken, LinkNotUsable
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import session_token_of
from app.core.form_errors import invalid_field, refuse_fields
from app.core.problem_codes import (
    CONFLICT,
    FIELD_INVALID_CHOICE,
    FIELD_INVALID_FORMAT,
    INVALID_LINK,
    REAUTHENTICATION_REQUIRED,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
    UNAUTHENTICATED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import RollBack, engine_of, unit_of_work
from app.platform.accounts.auth_emails import EmailContext, OutboxEmails
from app.platform.accounts.rate_limiting import count_email_change, too_many_requests
from app.platform.accounts.recent_authentication import require_recent_authentication
from app.platform.accounts.routes import LANGUAGE_FORMAT, MAX_EMAIL_LENGTH, TOKEN_FIELD_LENGTH
from app.platform.email.api import is_sendable_address

logger = logging.getLogger(__name__)

router = api_router()

NO_STORE = {"Cache-Control": "no-store"}


class EmailChangeRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: Annotated[str, Field(max_length=MAX_EMAIL_LENGTH)]
    # The language of the emails, one the application offers; the first one by default.
    language: Annotated[str | None, Field(pattern=LANGUAGE_FORMAT, max_length=35)] = None


class EmailChangeCompleteRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # The `token` of the link's fragment, which the page reads and sends here (ADR-0050).
    token: Annotated[str, Field(max_length=TOKEN_FIELD_LENGTH)]
    # The language of the notice to the former address; the first one offered by default.
    language: Annotated[str | None, Field(pattern=LANGUAGE_FORMAT, max_length=35)] = None


def _email_context(settings: Settings, public_url: str) -> EmailContext:
    return EmailContext(
        public_url=public_url,
        application=settings.application_name,
        link_lifetime_seconds=settings.email_change_link_lifetime_seconds,
    )


def _confirming_bearer(request: Request, settings: Settings) -> ConfirmingBearer | None:
    """The bearer token of the request, or `None` for a cookie, for no token, or while they are off."""
    token = session_token_of(request, settings)
    if token.value is None or token.transport != BEARER_TRANSPORT:
        return None
    return ConfirmingBearer(token.value, settings.session_lifetimes(BEARER_TRANSPORT))


@router.post(
    "/api/auth/email-change",
    operation_id="auth_email_change",
    status_code=202,
    response_class=Response,
    # 403: the session's last proof of identity is too old; the page asks for the password.
    responses={
        202: {"description": "A link is on its way if the address can be used."},
        **problem_responses(
            UNAUTHENTICATED, REAUTHENTICATION_REQUIRED, TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE
        ),
    },
)
async def email_change(
    body: EmailChangeRequest,
    request: Request,
    current: Annotated[CurrentSession, Depends(require_recent_authentication)],
) -> Response:
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        logger.error("an email change needs APP_PUBLIC_URL to make the link of its email")
        return problem(SERVICE_UNAVAILABLE)
    address = normalize_email(body.email)
    if address is None or not is_sendable_address(address):
        return refuse_fields(invalid_field("email", FIELD_INVALID_FORMAT.code))
    language = body.language or settings.enabled_locales[0]
    if language not in settings.enabled_locales:
        return refuse_fields(invalid_field("language", FIELD_INVALID_CHOICE.code))
    # Counted and committed before anything is written (ADR-0085). Over the account's limit the
    # request is refused; over the new address's it gets the usual answer and nothing is sent, so
    # the answer says nothing of what others asked for that address.
    decision = await count_email_change(request, current.account_id, address)
    if isinstance(decision, Response):
        return decision
    if isinstance(decision, Limited):
        if decision.scope is Scope.ACCOUNT:
            return too_many_requests(decision)
        return Response(status_code=202, headers=NO_STORE)
    async with unit_of_work(engine_of(request)) as session:
        await request_email_change(
            session,
            OutboxEmails(_email_context(settings, settings.public_url)),
            EmailChangeAsked(
                account_id=current.account_id,
                new_address=address,
                language=language,
                request_id=current_request_id.get(),
            ),
            utc_now(),
            dt.timedelta(seconds=settings.email_change_link_lifetime_seconds),
        )
    return Response(status_code=202, headers=NO_STORE)


@router.post(
    "/api/auth/email-change/complete",
    operation_id="auth_email_change_complete",
    status_code=204,
    response_class=Response,
    # 400: the link is unknown, used or expired. 409: another account has the address now.
    responses={
        204: {"description": "The account has its new address."},
        **problem_responses(INVALID_LINK, CONFLICT, SERVICE_UNAVAILABLE),
    },
)
async def complete(body: EmailChangeCompleteRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        logger.error("an email change needs APP_PUBLIC_URL to make the notice of its email")
        return problem(SERVICE_UNAVAILABLE)
    language = body.language or settings.enabled_locales[0]
    if language not in settings.enabled_locales:
        return refuse_fields(invalid_field("language", FIELD_INVALID_CHOICE.code))
    outcome: EmailChangeOutcome = LinkNotUsable()
    # One block: every write together. Only a completed change commits.
    async with unit_of_work(engine_of(request)) as session:
        outcome = await complete_email_change(
            session,
            OutboxEmails(_email_context(settings, settings.public_url)),
            EmailChangeCompletion(
                token_value=body.token,
                language=language,
                request_id=current_request_id.get(),
                bearer=_confirming_bearer(request, settings),
            ),
            utc_now(),
        )
        if not isinstance(outcome, EmailChanged):
            raise RollBack
    return answer_for(outcome)


def answer_for(outcome: EmailChangeOutcome) -> Response:
    match outcome:
        case EmailChanged():
            return Response(status_code=204, headers=NO_STORE)
        case LinkNotUsable():
            return problem(INVALID_LINK)
        case AddressTaken():
            return problem(CONFLICT)
