"""The re-authentication route: give the password again to make the session's proof recent.

`POST /api/auth/reauthenticate` checks the password of the account of the request's session and,
when it is right, records the instant on the session (ADR-0070, point 1). It answers `204`; `401`
when the request has no usable session; `403` with the code `incorrect_password` for a wrong
password or an account that has none. It is the way back after `reauthentication_required`.

Like sign-in, it reads, then verifies the password with no transaction open, then writes (rule 4).
CSRF is checked before routing, like every request that changes state.
"""

import logging
from typing import Annotated

from fastapi import Request, Response
from foundation_auth.passwords import PasswordAccepted
from foundation_auth.reauthentication import (
    CurrentSession,
    SessionPassword,
    find_session_with_password,
    record_reauthentication,
    record_reauthentication_failed,
)
from foundation_auth.sign_in import Occasion
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import no_session_headers, session_token_of
from app.core.problem_codes import INCORRECT_PASSWORD, UNAUTHENTICATED
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.routes import password_hashing_of
from app.platform.accounts.sign_in_routes import MAX_PASSWORD_LENGTH, NO_STORE

logger = logging.getLogger(__name__)

router = api_router()


class ReauthenticationRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    password: Annotated[str, Field(max_length=MAX_PASSWORD_LENGTH)]


@router.post(
    "/api/auth/reauthenticate",
    operation_id="auth_reauthenticate",
    status_code=204,
    response_class=Response,
    responses={
        204: {"description": "The password is right: the session's proof of identity is recent."},
        **problem_responses(UNAUTHENTICATED, INCORRECT_PASSWORD),
    },
)
async def reauthenticate(body: ReauthenticationRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    engine = engine_of(request)

    token = session_token_of(request, settings)

    # First block: only read.
    async with unit_of_work(engine) as session:
        found = await find_session_with_password(
            session,
            token.value,
            utc_now(),
            settings.session_lifetimes(token.transport),
            transport=token.transport,
        )
    if found is None:
        return problem(UNAUTHENTICATED, headers=no_session_headers(settings))

    # Between the blocks: the same hashing work whatever the account has.
    hashing = password_hashing_of(request)
    verified: PasswordAccepted | None = None
    current: CurrentSession
    if isinstance(found, SessionPassword):
        current = found.current
        check = await hashing.check(body.password, found.password_hash)
        verified = check if isinstance(check, PasswordAccepted) else None
    else:
        current = found
        await hashing.check_unknown_account(body.password)

    occasion = Occasion(now=utc_now(), request_id=current_request_id.get())
    # Second block: the proof, or the log line of the refusal, never both.
    async with unit_of_work(engine) as session:
        if verified is None:
            await record_reauthentication_failed(session, current, occasion)
        else:
            await record_reauthentication(session, current, occasion)
    if verified is None:
        return problem(INCORRECT_PASSWORD, headers=NO_STORE)
    return Response(status_code=204, headers=NO_STORE)
