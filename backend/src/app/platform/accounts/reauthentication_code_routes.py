"""Re-authentication by a code sent to the account's address, when it has no password (ADR-0070).

`POST /api/auth/reauthenticate/code` sends a code to the address of the session's account and
answers `202`; `POST /api/auth/reauthenticate/code/complete` takes the code, makes the session's
proof of identity recent and answers `204`, or `403 incorrect_code`. An account that has a password
is answered `403 password_required` by both: the password stays its proof.

The session is read first, then the attempt is counted, per client address and per account, in a
block of its own that commits, then the work is done in another (ADR-0085). Whoever asks holds a
session of the account, so both limits answer `429`: there is nothing to hide from them.
"""

import datetime as dt
import logging
from typing import Annotated, assert_never

from fastapi import Depends, Request, Response
from foundation_auth.rate_limit import ClientOperation, Limited, Operation
from foundation_auth.reauthentication import (
    CurrentSession,
    Reauthenticated,
    ReauthenticationRefused,
)
from foundation_auth.reauthentication_code import (
    CodeCheckOutcome,
    CodeRequestOutcome,
    CodeSent,
    PasswordRequired,
    ReauthenticationCodeAsked,
    SessionEnded,
    SubmittedCode,
    reauthenticate_with_code,
    request_reauthentication_code,
)
from foundation_auth.sign_in import Occasion
from foundation_auth.tokens import CODE_DIGITS
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.form_errors import invalid_field, refuse_fields
from app.core.problem_codes import (
    FIELD_INVALID_CHOICE,
    INCORRECT_CODE,
    PASSWORD_REQUIRED,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
    UNAUTHENTICATED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.auth_emails import EmailContext, OutboxEmails
from app.platform.accounts.rate_limiting import count_attempt, too_many_requests
from app.platform.accounts.recent_authentication import NO_STORE, require_session
from app.platform.accounts.routes import LANGUAGE_FORMAT

logger = logging.getLogger(__name__)

router = api_router()


class ReauthenticationCodeRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # The language of the email, one the application offers; the first one by default.
    language: Annotated[str | None, Field(pattern=LANGUAGE_FORMAT, max_length=35)] = None


class ReauthenticationCodeCompleteRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: Annotated[str, Field(pattern=rf"^[0-9]{{{CODE_DIGITS}}}$", repr=False)]


async def _refused_by_the_limiter(
    request: Request, operation: ClientOperation, current: CurrentSession
) -> Response | None:
    """The answer of an attempt over its limits (or of a limiter that is down), else `None`."""
    decision = await count_attempt(request, operation, str(current.account_id))
    if isinstance(decision, Response):
        return decision
    return too_many_requests(decision) if isinstance(decision, Limited) else None


@router.post(
    "/api/auth/reauthenticate/code",
    operation_id="auth_reauthenticate_code",
    status_code=202,
    response_class=Response,
    responses={
        202: {"description": "A code is on its way to the account's address."},
        **problem_responses(
            UNAUTHENTICATED, PASSWORD_REQUIRED, TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE
        ),
    },
)
async def ask_for_code(
    body: ReauthenticationCodeRequest,
    request: Request,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> Response:
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        logger.error("a re-authentication code needs APP_PUBLIC_URL to make the link of its email")
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
    language = body.language or settings.enabled_locales[0]
    if language not in settings.enabled_locales:
        return refuse_fields(invalid_field("language", FIELD_INVALID_CHOICE.code))
    refused = await _refused_by_the_limiter(request, Operation.REAUTHENTICATION_CODE, current)
    if refused is not None:
        return refused
    lifetime = dt.timedelta(seconds=settings.reauthentication_code_lifetime_seconds)
    emails = OutboxEmails(
        EmailContext(
            public_url=settings.public_url,
            application=settings.application_name,
            link_lifetime_seconds=settings.reauthentication_code_lifetime_seconds,
        )
    )
    async with unit_of_work(engine_of(request)) as session:
        outcome = await request_reauthentication_code(
            session,
            emails,
            ReauthenticationCodeAsked(current=current, language=language),
            utc_now(),
            lifetime,
        )
    return answer_for(outcome)


@router.post(
    "/api/auth/reauthenticate/code/complete",
    operation_id="auth_reauthenticate_code_complete",
    status_code=204,
    response_class=Response,
    responses={
        204: {"description": "The code is right: the session's proof of identity is recent."},
        **problem_responses(
            UNAUTHENTICATED,
            INCORRECT_CODE,
            PASSWORD_REQUIRED,
            TOO_MANY_REQUESTS,
            SERVICE_UNAVAILABLE,
        ),
    },
)
async def complete(
    body: ReauthenticationCodeCompleteRequest,
    request: Request,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> Response:
    refused = await _refused_by_the_limiter(request, Operation.REAUTHENTICATE, current)
    if refused is not None:
        return refused
    # Every outcome commits: a refused code has its log line to keep.
    async with unit_of_work(engine_of(request)) as session:
        outcome = await reauthenticate_with_code(
            session,
            SubmittedCode(current=current, code=body.code),
            Occasion(now=utc_now(), request_id=current_request_id.get()),
        )
    return answer_for(outcome)


def answer_for(outcome: CodeRequestOutcome | CodeCheckOutcome) -> Response:
    match outcome:
        case CodeSent():
            return Response(status_code=202, headers=NO_STORE)
        case Reauthenticated():
            return Response(status_code=204, headers=NO_STORE)
        case ReauthenticationRefused():
            return problem(INCORRECT_CODE, headers=NO_STORE)
        case PasswordRequired():
            return problem(PASSWORD_REQUIRED, headers=NO_STORE)
        case SessionEnded():
            return problem(UNAUTHENTICATED, headers=NO_STORE)
        case _:
            assert_never(outcome)
