"""The sign-in and sign-out routes (C02, ADR-0018, ADR-0019).

`POST /api/auth/sign-in` answers one `401` for a wrong password, an address with no account and an
account that may not sign in, and does the same work for the three: the password is always checked
against a hash, the stored one or the dummy one made at start. The password is checked between two
units of work, with no transaction open (rule 4). `POST /api/auth/sign-out` ends the session of the
request on the server and clears the cookie.

Both are checked for CSRF like every request that changes state, by the guard that runs before
routing (`core/session_guard.py`).
"""

import datetime as dt
import logging
from typing import Annotated

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.emails import normalize_email
from foundation_auth.passwords import PasswordAccepted
from foundation_auth.rate_limit import Limited, Operation
from foundation_auth.sessions import clear_cookie_header, cookie_token, set_cookie_header
from foundation_auth.sign_in import (
    LocalCredential,
    Occasion,
    OpenSession,
    SignedIn,
    find_local_credential,
    record_sign_in,
    record_sign_in_failed,
    sign_out,
)
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.problem_codes import SERVICE_UNAVAILABLE, TOO_MANY_REQUESTS, UNAUTHENTICATED
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.rate_limiting import count_attempt, too_many_requests
from app.platform.accounts.routes import password_hashing_of

logger = logging.getLogger(__name__)

# No release flag: signing in needs an account, and only the sign-up routes (behind `sign_up`)
# make one.
router = api_router()

MAX_EMAIL_LENGTH = 320
# A longer password cannot be one the application accepted (the sign-up limit), and an unbounded
# one would make the hash cost whatever the sender chooses.
MAX_PASSWORD_LENGTH = 1024
NO_STORE = {"Cache-Control": "no-store"}


class SignInRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: Annotated[str, Field(max_length=MAX_EMAIL_LENGTH)]
    password: Annotated[str, Field(max_length=MAX_PASSWORD_LENGTH)]


class SignedInAccount(BaseModel):
    model_config = ConfigDict(frozen=True)

    account_id: str
    email: str


def session_token_of(request: Request, settings: Settings) -> str | None:
    """The token of the session cookie, with a cookie split in several headers made one."""
    header = "; ".join(request.headers.getlist("cookie")) or None
    return cookie_token(header, settings.session_cookie())


@router.post(
    "/api/auth/sign-in",
    operation_id="auth_sign_in",
    response_model=SignedInAccount,
    responses=problem_responses(UNAUTHENTICATED, TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE),
)
async def sign_in(body: SignInRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    hashing = password_hashing_of(request)
    engine = engine_of(request)
    address = normalize_email(body.email)

    # Before any work: every attempt is counted and committed, then the refusal is sent (ADR-0085).
    decision = await count_attempt(request, Operation.SIGN_IN, address)
    if isinstance(decision, Response):
        return decision
    if isinstance(decision, Limited):
        return too_many_requests(decision)

    # First block: only read. An address no account can have is an unknown account.
    credential: LocalCredential | None = None
    if address is not None:
        async with unit_of_work(engine) as session:
            credential = await find_local_credential(session, address)

    # Between the blocks: the same hashing work whatever the account is.
    verified: PasswordAccepted | None = None
    if credential is not None and credential.may_sign_in:
        check = await hashing.check(body.password, credential.password_hash)
        verified = check if isinstance(check, PasswordAccepted) else None
    else:
        await hashing.check_unknown_account(body.password)

    now = utc_now()
    occasion = Occasion(now=now, request_id=current_request_id.get())
    # Second block: the session, or the log line of the refusal, never both.
    outcome: SignedIn | None = None
    async with unit_of_work(engine) as session:
        if credential is None or verified is None:
            await record_sign_in_failed(session, credential, occasion)
        else:
            outcome = await record_sign_in(
                session,
                credential,
                verified.new_hash,
                occasion,
                OpenSession(
                    lifetimes=settings.session_lifetimes(),
                    previous_token=session_token_of(request, settings),
                ),
            )
    return answer_sign_in(outcome, address, settings, now)


def answer_sign_in(
    outcome: SignedIn | None, address: str | None, settings: Settings, now: dt.datetime
) -> Response:
    if outcome is None or address is None:
        return problem(UNAUTHENTICATED, headers=NO_STORE)
    max_age = int((outcome.started.expires_at - now).total_seconds())
    signed_in = SignedInAccount(account_id=str(outcome.account_id), email=address)
    return JSONResponse(
        signed_in.model_dump(),
        headers={
            "Set-Cookie": set_cookie_header(
                settings.session_cookie(), outcome.started.token.value, max_age
            ),
            **NO_STORE,
        },
    )


@router.post(
    "/api/auth/sign-out",
    operation_id="auth_sign_out",
    status_code=204,
    response_class=Response,
    responses={204: {"description": "The session is ended on the server and the cookie cleared."}},
)
async def sign_out_route(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    token = session_token_of(request, settings)
    async with unit_of_work(engine_of(request)) as session:
        await sign_out(session, token, Occasion(utc_now(), current_request_id.get()))
    return Response(
        status_code=204,
        headers={"Set-Cookie": clear_cookie_header(settings.session_cookie()), **NO_STORE},
    )
