"""An operator's own password and sessions: `/api/operator/auth/password` and
`/api/operator/auth/sessions` (ADR-0116, BKO-R52, BKO-D49).

Reading takes a session; a change takes a fresh proof as well.
"""

import uuid
from typing import Annotated, assert_never

from fastapi import Depends, Request, Response
from foundation_auth.password_policy import password_faults
from foundation_auth.passwords import PasswordAccepted
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import format_instant, utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.form_errors import password_error, refuse_fields
from app.core.problem_codes import (
    CSRF_FAILED,
    INCORRECT_PASSWORD,
    OPERATOR_SESSION_REQUIRED,
    SERVICE_UNAVAILABLE,
    STEP_UP_REQUIRED,
    TOO_MANY_REQUESTS,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.process import password_hashing_of
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.operators.attempts import refuse_password_attempt
from app.platform.operators.auth_routes import MAX_SECRET_LENGTH, NO_STORE
from app.platform.operators.fresh_proof_routes import fresh_proof_unit_of_work, require_fresh_proof
from app.platform.operators.models import SecondFactor
from app.platform.operators.own_access import (
    PasswordChange,
    PasswordChanged,
    change_password,
    end_other_sessions,
    list_open_sessions,
)
from app.platform.operators.sessions import SignedInOperator
from app.platform.operators.sign_in import CredentialNoLongerValid, find_credential
from app.platform.operators.sign_in_routes import (
    Instant,
    operator_unit_of_work,
    require_operator_session,
)

router = api_router()


class OperatorPasswordChangeRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    current_password: Annotated[str, Field(max_length=MAX_SECRET_LENGTH)]
    # The new one.
    password: str


class OperatorOpenSession(BaseModel):
    """One of the operator's open sessions."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    # Whether it is the session of the request.
    is_current: bool
    # What signed in.
    second_factor: SecondFactor
    created_at: Instant
    # Written a minute late at most.
    last_seen_at: Instant
    expires_at: Instant


class OperatorSessionList(BaseModel):
    """Every open session of the operator, the latest sign-in first."""

    model_config = ConfigDict(frozen=True)

    sessions: tuple[OperatorOpenSession, ...]


@router.post(
    "/api/operator/auth/password",
    operation_id="operator_password_change",
    status_code=204,
    response_class=Response,
    # 403: the current password is wrong, or the second factor was not proved lately.
    responses={
        204: {"description": "The password is changed and the operator's other sessions ended."},
        **problem_responses(
            OPERATOR_SESSION_REQUIRED,
            INCORRECT_PASSWORD,
            STEP_UP_REQUIRED,
            CSRF_FAILED,
            TOO_MANY_REQUESTS,
            SERVICE_UNAVAILABLE,
        ),
    },
)
async def change_own_password(
    body: OperatorPasswordChangeRequest,
    request: Request,
    signed_in: Annotated[SignedInOperator, Depends(require_fresh_proof)],
) -> Response:
    settings: Settings = request.app.state.settings
    # First: a password to choose again must not cost the person an attempt.
    faults = password_faults(body.password, settings.password_minimum_length)
    if faults:
        return refuse_fields(*(password_error(fault) for fault in faults))
    # With the sign-in's attempts: a session is no way to try more passwords (BKO-R8).
    refusal = await refuse_password_attempt(request, signed_in.email)
    if refusal is not None:
        return refusal
    async with unit_of_work(engine_of(request)) as session:
        credential = await find_credential(session, signed_in.email)
    if credential is None:
        return problem(OPERATOR_SESSION_REQUIRED, headers=NO_STORE)

    # Between the blocks: no transaction is open while a password is hashed (ADR-0009).
    hashing = password_hashing_of(request)
    check = await hashing.check(body.current_password, credential.password_hash)
    if not isinstance(check, PasswordAccepted):
        return problem(INCORRECT_PASSWORD, headers=NO_STORE)
    change = PasswordChange(credential.password_hash, await hashing.hash(body.password))

    now = utc_now()
    async with fresh_proof_unit_of_work(request, signed_in, now) as session:
        outcome = await change_password(session, signed_in, change, now)
    match outcome:
        case PasswordChanged():
            return Response(status_code=204, headers=NO_STORE)
        case CredentialNoLongerValid():
            return problem(INCORRECT_PASSWORD, headers=NO_STORE)
        case _:
            assert_never(outcome)


@router.get(
    "/api/operator/auth/sessions",
    operation_id="operator_sessions_list",
    responses=problem_responses(OPERATOR_SESSION_REQUIRED),
)
async def read_sessions(
    request: Request,
    response: Response,
    signed_in: Annotated[SignedInOperator, Depends(require_operator_session)],
) -> OperatorSessionList:
    settings: Settings = request.app.state.settings
    async with operator_unit_of_work(request) as session:
        opened = await list_open_sessions(
            session, signed_in.operator_id, settings.operator_session_lifetimes(), utc_now()
        )
    response.headers.update(NO_STORE)
    return OperatorSessionList(
        sessions=tuple(
            OperatorOpenSession(
                id=own_session.id,
                is_current=own_session.id == signed_in.session_id,
                second_factor=own_session.second_factor,
                created_at=format_instant(own_session.created_at),
                last_seen_at=format_instant(own_session.last_seen_at),
                expires_at=format_instant(own_session.expires_at),
            )
            for own_session in opened
        )
    )


@router.post(
    "/api/operator/auth/sessions/revoke-others",
    operation_id="operator_sessions_revoke_others",
    status_code=204,
    response_class=Response,
    responses={
        204: {"description": "The session of the request is the only one left."},
        **problem_responses(OPERATOR_SESSION_REQUIRED, STEP_UP_REQUIRED, CSRF_FAILED),
    },
)
async def revoke_other_sessions(
    request: Request, signed_in: Annotated[SignedInOperator, Depends(require_fresh_proof)]
) -> Response:
    now = utc_now()
    async with fresh_proof_unit_of_work(request, signed_in, now) as session:
        await end_other_sessions(session, signed_in, now)
    return Response(status_code=204, headers=NO_STORE)
