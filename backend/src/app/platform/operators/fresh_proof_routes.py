"""The fresh proof of an operator: `/api/operator/auth/step-up`, and the dependency that asks for it.

A route that makes a sensitive change takes `require_fresh_proof` in the place of
`require_operator_session`, and declares `STEP_UP_REQUIRED` among its answers. The page then asks
for a code, sends it here and tries again (ADR-0116, rule 11).
"""

from typing import Annotated, assert_never

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse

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
from app.platform.operators.auth_routes import NO_STORE, totp_key_of
from app.platform.operators.cookies import operator_session_cookie
from app.platform.operators.factors import SecondFactorProof
from app.platform.operators.fresh_proof import (
    FreshProofRefused,
    SessionEnded,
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

    async with unit_of_work(engine_of(request)) as session:
        outcome = await prove_again(
            session,
            signed_in.operator_id,
            token_in(request, operator_session_cookie(settings)),
            SecondFactorProof(body.second_factor, body.code),
            totp_key_of(settings),
            settings.operator_session_lifetimes(),
            utc_now(),
        )
    match outcome:
        case SignedInOperator():
            return JSONResponse(shown_session(outcome).model_dump(mode="json"), headers=NO_STORE)
        case SessionEnded():
            return problem(OPERATOR_SESSION_REQUIRED, headers=NO_STORE)
        case FreshProofRefused():
            return problem(INCORRECT_SECOND_FACTOR, headers=NO_STORE)
        case _:
            assert_never(outcome)
