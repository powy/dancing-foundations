"""The fresh proof of an operator: `/api/operator/auth/step-up`, and the dependency that asks for it.

A route that makes a sensitive change takes `require_fresh_proof` in the place of
`require_operator_session`, and declares `STEP_UP_REQUIRED` among its answers. The page then asks
for a code, sends it here and tries again (ADR-0116, rule 11).
"""

from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse

from app.core.contract_route import api_router
from app.core.problem_codes import (
    CSRF_FAILED,
    INCORRECT_SECOND_FACTOR,
    OPERATOR_SESSION_REQUIRED,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
)
from app.core.problem_openapi import problem_responses
from app.platform.operators.auth_routes import NO_STORE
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
async def step_up(
    body: OperatorSecondFactorRequest,
    request: Request,
    signed_in: Annotated[SignedInOperator, Depends(require_operator_session)],
) -> Response:
    return JSONResponse(shown_session(signed_in).model_dump(mode="json"), headers=NO_STORE)
