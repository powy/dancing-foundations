"""The fresh proof of an operator: `/api/operator/auth/step-up`, and the dependency that asks for it.

A route that makes a sensitive change takes `require_fresh_proof` in the place of
`require_operator_session`, declares `STEP_UP_REQUIRED` among its answers and writes in a
`fresh_proof_unit_of_work`, which asks for the session and the proof again, under a lock. The page
that is refused asks for a code, sends it here and tries again (ADR-0116, rule 11).
"""

import datetime as dt
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, assert_never

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.sessions import set_cookie_header
from foundation_auth.tokens import issue_token
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import token_in
from app.core.problem_codes import (
    CSRF_FAILED,
    INCORRECT_SECOND_FACTOR,
    OPERATOR_SESSION_REQUIRED,
    SERVICE_UNAVAILABLE,
    STEP_UP_REQUIRED,
    TOO_MANY_REQUESTS,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import ProblemError, problem
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.operators.attempts import refuse_fresh_proof_attempt
from app.platform.operators.auth_routes import NO_STORE
from app.platform.operators.cookies import operator_session_cookie
from app.platform.operators.factors import SecondFactorProof, totp_key_of
from app.platform.operators.fresh_proof import (
    FreshProofRefused,
    SessionEnded,
    SessionInUse,
    hold_session,
    proof_is_fresh,
    prove_again,
)
from app.platform.operators.sessions import SignedInOperator
from app.platform.operators.sign_in_routes import (
    OperatorSecondFactorRequest,
    OperatorSessionResponse,
    require_operator_session,
    shown_session,
)

router = api_router()


async def require_fresh_proof(
    signed_in: Annotated[SignedInOperator, Depends(require_operator_session)],
) -> SignedInOperator:
    """The signed-in operator, whose second factor was proved less than five minutes ago."""
    if not proof_is_fresh(signed_in.second_factor_proved_at, utc_now()):
        raise ProblemError(STEP_UP_REQUIRED, headers=NO_STORE)
    return signed_in


def session_in_use(request: Request, signed_in: SignedInOperator) -> SessionInUse:
    settings: Settings = request.app.state.settings
    return SessionInUse(
        signed_in.operator_id,
        token_in(request, operator_session_cookie(settings)),
        settings.operator_session_lifetimes(),
    )


@asynccontextmanager
async def fresh_proof_unit_of_work(
    request: Request, signed_in: SignedInOperator, now: dt.datetime
) -> AsyncIterator[AsyncSession]:
    """A transaction for a sensitive change of the operator's own access (ADR-0009, rule 4).

    The rows of the operator and of the session are locked first, so two changes of one operator
    wait for each other. A session ended since the request began raises the `401`, and a proof that
    grew old the `403`, before the block's work.
    """

    async def guard(session: AsyncSession) -> None:
        held = await hold_session(session, session_in_use(request, signed_in), now)
        # Read once the locks are held: the wait for them has no limit of its own.
        held_at = utc_now()
        if isinstance(held, SessionEnded) or held.expires_at <= held_at:
            raise ProblemError(OPERATOR_SESSION_REQUIRED, headers=NO_STORE)
        if not proof_is_fresh(held.second_factor_proved_at, held_at):
            raise ProblemError(STEP_UP_REQUIRED, headers=NO_STORE)

    async with unit_of_work(engine_of(request), guard=guard) as session:
        yield session


@router.post(
    "/api/operator/auth/step-up",
    operation_id="operator_step_up",
    response_model=OperatorSessionResponse,
    # 401: no session. 403: the code is wrong or already used, or the request has no proof of its
    # origin (`core/session_guard.py`).
    responses=problem_responses(
        OPERATOR_SESSION_REQUIRED,
        INCORRECT_SECOND_FACTOR,
        CSRF_FAILED,
        TOO_MANY_REQUESTS,
        SERVICE_UNAVAILABLE,
    ),
)
async def give_fresh_proof(
    body: OperatorSecondFactorRequest,
    request: Request,
    signed_in: Annotated[SignedInOperator, Depends(require_operator_session)],
) -> Response:
    settings: Settings = request.app.state.settings
    refusal = await refuse_fresh_proof_attempt(request, signed_in.operator_id)
    if refusal is not None:
        return refusal

    token = issue_token()
    now = utc_now()
    async with unit_of_work(engine_of(request)) as session:
        outcome = await prove_again(
            session,
            session_in_use(request, signed_in),
            SecondFactorProof(body.second_factor, body.code),
            totp_key_of(settings),
            token.token_hash,
            now,
        )
    match outcome:
        case SignedInOperator():
            max_age = int((outcome.expires_at - now).total_seconds())
            cookie = set_cookie_header(operator_session_cookie(settings), token.value, max_age)
            return JSONResponse(
                shown_session(outcome).model_dump(mode="json"),
                headers={**NO_STORE, "Set-Cookie": cookie},
            )
        case SessionEnded():
            return problem(OPERATOR_SESSION_REQUIRED, headers=NO_STORE)
        case FreshProofRefused():
            return problem(INCORRECT_SECOND_FACTOR, headers=NO_STORE)
        case _:
            assert_never(outcome)
