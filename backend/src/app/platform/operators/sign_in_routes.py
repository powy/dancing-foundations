"""How an active operator signs in and out: `/api/operator/auth` (ADR-0116, BKO-D45).

`sign-in` takes the password and `sign-in/factor` the second factor, which alone opens a session.
`session` shows it and `sign-out` ends it. Each attempt is counted before it is checked
(`attempts.py`). A wrong password, an unknown address and an operator who
may not sign in have one answer and cost the same work. The session cookie is the only
credential: a bearer token is never read (ADR-0114, rule 6).
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, assert_never

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.passwords import PasswordAccepted
from foundation_auth.sessions import clear_cookie_header, set_cookie_header
from foundation_auth.tokens import issue_token
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import format_instant, utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import token_in
from app.core.problem_codes import (
    CSRF_FAILED,
    INCORRECT_SECOND_FACTOR,
    OPERATOR_SESSION_REQUIRED,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
    UNAUTHENTICATED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import ProblemError, problem
from app.core.process import password_hashing_of
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.operators.attempts import (
    refuse_password_attempt,
    refuse_second_factor_attempt,
)
from app.platform.operators.auth_routes import MAX_SECRET_LENGTH, NO_STORE
from app.platform.operators.cookies import operator_session_cookie, pending_sign_in_cookie
from app.platform.operators.factors import SecondFactorProof, totp_key_of
from app.platform.operators.invitations import operator_address
from app.platform.operators.models import OperatorRole, SecondFactor
from app.platform.operators.sessions import (
    NewSession,
    SignedInOperator,
    end_session,
    find_session,
)
from app.platform.operators.sign_in import (
    PENDING_SIGN_IN_LIFETIME,
    CredentialNoLongerValid,
    IncorrectSecondFactor,
    NoPendingSignIn,
    SecondFactorAwaited,
    complete_sign_in,
    find_credential,
    find_signing_in_operator,
    start_sign_in,
)

router = api_router()

MAX_EMAIL_LENGTH = 320
Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class OperatorSignInRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: Annotated[str, Field(max_length=MAX_EMAIL_LENGTH)]
    # A longer password cannot be one that was accepted, and would cost a hash of any size.
    password: Annotated[str, Field(max_length=MAX_SECRET_LENGTH)]


class OperatorSecondFactorRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    second_factor: SecondFactor
    code: Annotated[str, Field(max_length=MAX_SECRET_LENGTH)]


class OperatorSessionResponse(BaseModel):
    """The session of a signed-in operator."""

    model_config = ConfigDict(frozen=True)

    operator_id: uuid.UUID
    email: str
    display_name: str
    role: OperatorRole
    # When the second factor was last proved: at the sign-in, first.
    second_factor_proved_at: Instant
    # The latest end of the session; it ends before after a time without a request.
    expires_at: Instant


async def _signed_in_operator(session: AsyncSession, request: Request) -> SignedInOperator:
    settings: Settings = request.app.state.settings
    signed_in = await find_session(
        session,
        token_in(request, operator_session_cookie(settings)),
        settings.operator_session_lifetimes(),
        utc_now(),
    )
    if signed_in is None:
        raise ProblemError(OPERATOR_SESSION_REQUIRED, headers=NO_STORE)
    return signed_in


async def require_operator_session(request: Request) -> SignedInOperator:
    """The signed-in operator of the request, or the `401` that says there is none."""
    async with unit_of_work(engine_of(request)) as session:
        return await _signed_in_operator(session, request)


@asynccontextmanager
async def operator_unit_of_work(request: Request) -> AsyncIterator[AsyncSession]:
    """A transaction that reads for a signed-in operator: the session is asked for again in it
    (ADR-0009). A change takes `fresh_proof_unit_of_work`, which locks."""

    async def guard(session: AsyncSession) -> None:
        await _signed_in_operator(session, request)

    async with unit_of_work(engine_of(request), guard=guard) as session:
        yield session


@router.post(
    "/api/operator/auth/sign-in",
    operation_id="operator_sign_in",
    status_code=204,
    response_class=Response,
    # 401: one answer whether the address, the password or the operator's status is the reason.
    responses={
        204: {"description": "The password is right; the cookie carries the pending sign-in."},
        **problem_responses(UNAUTHENTICATED, TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE),
    },
)
async def sign_in(body: OperatorSignInRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    hashing = password_hashing_of(request)
    engine = engine_of(request)
    address = operator_address(body.email)
    refusal = await refuse_password_attempt(request, address)
    if refusal is not None:
        return refusal

    credential = None
    if address is not None:
        async with unit_of_work(engine) as session:
            credential = await find_credential(session, address)

    # Between the blocks: the same hashing work whoever the address is.
    if credential is None:
        await hashing.check_unknown_account(body.password)
        return problem(UNAUTHENTICATED, headers=NO_STORE)
    check = await hashing.check(body.password, credential.password_hash)
    if not isinstance(check, PasswordAccepted):
        return problem(UNAUTHENTICATED, headers=NO_STORE)

    pending = issue_token()
    async with unit_of_work(engine) as session:
        outcome = await start_sign_in(
            session, credential, check.new_hash, pending.token_hash, utc_now()
        )
    match outcome:
        case SecondFactorAwaited():
            max_age = int(PENDING_SIGN_IN_LIFETIME.total_seconds())
            cookie = set_cookie_header(pending_sign_in_cookie(settings), pending.value, max_age)
            return Response(status_code=204, headers={**NO_STORE, "Set-Cookie": cookie})
        case CredentialNoLongerValid():
            return problem(UNAUTHENTICATED, headers=NO_STORE)
        case _:
            assert_never(outcome)


@router.post(
    "/api/operator/auth/sign-in/factor",
    operation_id="operator_sign_in_complete",
    response_model=OperatorSessionResponse,
    # 401: no sign-in awaits its second factor. 403: the code is wrong or already used, or the
    # request has no proof of its origin (`core/session_guard.py`).
    responses=problem_responses(
        OPERATOR_SESSION_REQUIRED,
        INCORRECT_SECOND_FACTOR,
        CSRF_FAILED,
        TOO_MANY_REQUESTS,
        SERVICE_UNAVAILABLE,
    ),
)
async def prove_second_factor(body: OperatorSecondFactorRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    pending_cookie = pending_sign_in_cookie(settings)
    session_cookie = operator_session_cookie(settings)
    engine = engine_of(request)
    pending_token = token_in(request, pending_cookie)
    async with unit_of_work(engine) as session:
        operator_id = await find_signing_in_operator(session, pending_token, utc_now())
    if operator_id is None:
        return problem(OPERATOR_SESSION_REQUIRED, headers=NO_STORE)
    refusal = await refuse_second_factor_attempt(request, operator_id)
    if refusal is not None:
        return refusal

    token = issue_token()
    now = utc_now()
    async with unit_of_work(engine) as session:
        outcome = await complete_sign_in(
            session,
            pending_token,
            SecondFactorProof(body.second_factor, body.code),
            totp_key_of(settings),
            NewSession(
                token.token_hash,
                settings.operator_session_lifetimes(),
                token_in(request, session_cookie),
            ),
            now,
        )
    match outcome:
        case SignedInOperator():
            max_age = int((outcome.expires_at - now).total_seconds())
            response = JSONResponse(
                shown_session(outcome).model_dump(mode="json"), headers=NO_STORE
            )
            for cookie in (
                set_cookie_header(session_cookie, token.value, max_age),
                clear_cookie_header(pending_cookie),
            ):
                response.headers.append("Set-Cookie", cookie)
            return response
        case NoPendingSignIn():
            return problem(OPERATOR_SESSION_REQUIRED, headers=NO_STORE)
        case IncorrectSecondFactor():
            return problem(INCORRECT_SECOND_FACTOR, headers=NO_STORE)
        case _:
            assert_never(outcome)


@router.get(
    "/api/operator/auth/session",
    operation_id="operator_session_get",
    responses=problem_responses(OPERATOR_SESSION_REQUIRED),
)
async def read_session(
    response: Response, signed_in: Annotated[SignedInOperator, Depends(require_operator_session)]
) -> OperatorSessionResponse:
    response.headers.update(NO_STORE)
    return shown_session(signed_in)


@router.post(
    "/api/operator/auth/sign-out",
    operation_id="operator_sign_out",
    status_code=204,
    response_class=Response,
    responses={204: {"description": "The session is ended on the server and the cookie cleared."}},
)
async def sign_out(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    cookie = operator_session_cookie(settings)
    async with unit_of_work(engine_of(request)) as session:
        await end_session(session, token_in(request, cookie))
    return Response(
        status_code=204, headers={**NO_STORE, "Set-Cookie": clear_cookie_header(cookie)}
    )


def shown_session(signed_in: SignedInOperator) -> OperatorSessionResponse:
    return OperatorSessionResponse(
        operator_id=signed_in.operator_id,
        email=signed_in.email,
        display_name=signed_in.display_name,
        role=signed_in.role,
        second_factor_proved_at=format_instant(signed_in.second_factor_proved_at),
        expires_at=format_instant(signed_in.expires_at),
    )
