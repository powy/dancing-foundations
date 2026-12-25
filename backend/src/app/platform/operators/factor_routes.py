"""An operator's authenticators and recovery codes: `/api/operator/auth/factors` and
`/api/operator/auth/recovery-codes` (ADR-0116, BKO-R52).

`factors/totp` shows a new authenticator secret and `factors/totp/confirm` takes a first code of it.
An open enrollment stands for the session on these two (BKO-D44): the confirmation then activates
the operator and shows the ten recovery codes once. Everywhere else, and on these two without an
enrollment, a change needs a fresh proof.
"""

import uuid
from typing import Annotated, Literal, assert_never

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.second_factor import (
    issue_recovery_codes,
    issue_totp_secret,
    totp_uri,
    written_totp_secret,
)
from foundation_auth.sessions import clear_cookie_header
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import format_instant, utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import token_in
from app.core.problem_codes import (
    CONFLICT,
    CSRF_FAILED,
    INCORRECT_SECOND_FACTOR,
    NOT_FOUND,
    OPERATOR_SESSION_REQUIRED,
    STEP_UP_REQUIRED,
    VALIDATION_FAILED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.operators.auth_routes import MAX_SECRET_LENGTH, NO_STORE
from app.platform.operators.cookies import enrollment_cookie
from app.platform.operators.enrollment import (
    IncorrectCode,
    NoEnrollment,
    OperatorEnrolled,
    confirm_authenticator,
    replace_authenticator,
)
from app.platform.operators.factors import store_new_authenticator, totp_key_of
from app.platform.operators.fresh_proof_routes import fresh_proof_unit_of_work, require_fresh_proof
from app.platform.operators.own_access import (
    AuthenticatorAdded,
    AuthenticatorNotFound,
    AuthenticatorRemoved,
    LastAuthenticator,
    add_authenticator,
    list_factors,
    remove_authenticator,
    renew_recovery_codes,
)
from app.platform.operators.sessions import SignedInOperator
from app.platform.operators.sign_in_routes import (
    Instant,
    operator_unit_of_work,
    require_operator_session,
)

router = api_router()


class OperatorAuthenticator(BaseModel):
    """A new authenticator secret, to put in an authenticator application."""

    model_config = ConfigDict(frozen=True)

    # In base32, for a person who types it.
    secret: str
    # The `otpauth://` address a page draws as a QR code.
    uri: str


class OperatorAuthenticatorConfirmRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: Annotated[str, Field(max_length=MAX_SECRET_LENGTH)]


class OperatorRecoveryCodes(BaseModel):
    """The recovery codes, shown this once."""

    model_config = ConfigDict(frozen=True)

    recovery_codes: tuple[str, ...]


class OperatorFactorResponse(BaseModel):
    """A confirmed factor of the signed-in operator."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    type: Literal["totp"]
    created_at: Instant


class OperatorFactorList(BaseModel):
    """What can prove the operator's second factor. The recovery codes are no factor of the list:
    one can be the last way in, and they run out."""

    model_config = ConfigDict(frozen=True)

    factors: tuple[OperatorFactorResponse, ...]
    recovery_codes_left: int


@router.get(
    "/api/operator/auth/factors",
    operation_id="operator_factors_list",
    responses=problem_responses(OPERATOR_SESSION_REQUIRED),
)
async def read_factors(
    request: Request,
    response: Response,
    signed_in: Annotated[SignedInOperator, Depends(require_operator_session)],
) -> OperatorFactorList:
    async with operator_unit_of_work(request) as session:
        own = await list_factors(session, signed_in.operator_id)
    response.headers.update(NO_STORE)
    return OperatorFactorList(
        factors=tuple(
            OperatorFactorResponse(
                id=factor.id, type="totp", created_at=format_instant(factor.created_at)
            )
            for factor in own.authenticators
        ),
        recovery_codes_left=own.recovery_codes_left,
    )


@router.post(
    "/api/operator/auth/factors/totp",
    operation_id="operator_totp_enroll",
    # 401: neither an enrollment is open nor a session. 403: a session with no fresh proof.
    response_model=OperatorAuthenticator,
    responses=problem_responses(OPERATOR_SESSION_REQUIRED, STEP_UP_REQUIRED, CSRF_FAILED),
)
async def enroll_totp(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    # The fixed secret of development and tests, when it is set (BKO-D43).
    secret = settings.operator_fixed_totp_secret_bytes() or issue_totp_secret()
    async with unit_of_work(engine_of(request)) as session:
        outcome = await replace_authenticator(
            session, _enrollment_token(request), secret, totp_key_of(settings), utc_now()
        )
    if isinstance(outcome, NoEnrollment):
        return await _show_another_authenticator(request)
    return _shown_authenticator(secret, settings, outcome.email)


async def _show_another_authenticator(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    signed_in = await _freshly_proved(request)
    # Never the fixed secret: two authenticators with one secret would accept one code twice.
    secret = issue_totp_secret()
    now = utc_now()
    async with fresh_proof_unit_of_work(request, signed_in, now) as session:
        await store_new_authenticator(
            session, signed_in.operator_id, secret, totp_key_of(settings), now
        )
    return _shown_authenticator(secret, settings, signed_in.email)


@router.post(
    "/api/operator/auth/factors/totp/confirm",
    operation_id="operator_totp_confirm",
    response_model=OperatorRecoveryCodes,
    # 403: the code is wrong, or no authenticator was asked for; or a session with no fresh proof.
    responses={
        200: {"description": "The enrollment is over; the recovery codes, shown this once."},
        204: {"description": "The signed-in operator has one more authenticator."},
        **problem_responses(
            OPERATOR_SESSION_REQUIRED, INCORRECT_SECOND_FACTOR, STEP_UP_REQUIRED, CSRF_FAILED
        ),
    },
)
async def confirm_totp(body: OperatorAuthenticatorConfirmRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    recovery_codes = issue_recovery_codes()
    async with unit_of_work(engine_of(request)) as session:
        outcome = await confirm_authenticator(
            session,
            _enrollment_token(request),
            body.code,
            totp_key_of(settings),
            [code.code_hash for code in recovery_codes],
            utc_now(),
        )
    match outcome:
        case OperatorEnrolled():
            cleared = clear_cookie_header(enrollment_cookie(settings))
            return _shown_recovery_codes(
                [code.value for code in recovery_codes], {"Set-Cookie": cleared}
            )
        case NoEnrollment():
            return await _confirm_another_authenticator(request, body.code)
        case IncorrectCode():
            return problem(INCORRECT_SECOND_FACTOR, headers=NO_STORE)
        case _:
            assert_never(outcome)


async def _confirm_another_authenticator(request: Request, code: str) -> Response:
    signed_in = await _freshly_proved(request)
    key = totp_key_of(request.app.state.settings)
    now = utc_now()
    async with fresh_proof_unit_of_work(request, signed_in, now) as session:
        outcome = await add_authenticator(session, signed_in.operator_id, code, key, now)
    match outcome:
        case AuthenticatorAdded():
            return Response(status_code=204, headers=NO_STORE)
        case IncorrectCode():
            return problem(INCORRECT_SECOND_FACTOR, headers=NO_STORE)
        case _:
            assert_never(outcome)


@router.delete(
    "/api/operator/auth/factors/{factor_id}",
    operation_id="operator_factor_delete",
    status_code=204,
    response_class=Response,
    # 404: the operator has no such factor. 409: it is their last one.
    responses={
        204: {"description": "The factor proves nothing any more."},
        **problem_responses(
            OPERATOR_SESSION_REQUIRED,
            STEP_UP_REQUIRED,
            CSRF_FAILED,
            NOT_FOUND,
            CONFLICT,
            VALIDATION_FAILED,
        ),
    },
)
async def delete_factor(
    factor_id: uuid.UUID,
    request: Request,
    signed_in: Annotated[SignedInOperator, Depends(require_fresh_proof)],
) -> Response:
    now = utc_now()
    async with fresh_proof_unit_of_work(request, signed_in, now) as session:
        removal = await remove_authenticator(session, signed_in.operator_id, factor_id, now)
    match removal:
        case AuthenticatorRemoved():
            return Response(status_code=204, headers=NO_STORE)
        case AuthenticatorNotFound():
            return problem(NOT_FOUND, headers=NO_STORE)
        case LastAuthenticator():
            return problem(CONFLICT, headers=NO_STORE)
        case _:
            assert_never(removal)


@router.post(
    "/api/operator/auth/recovery-codes",
    operation_id="operator_recovery_codes_renew",
    response_model=OperatorRecoveryCodes,
    responses=problem_responses(OPERATOR_SESSION_REQUIRED, STEP_UP_REQUIRED, CSRF_FAILED),
)
async def renew_own_recovery_codes(
    request: Request, signed_in: Annotated[SignedInOperator, Depends(require_fresh_proof)]
) -> Response:
    recovery_codes = issue_recovery_codes()
    now = utc_now()
    async with fresh_proof_unit_of_work(request, signed_in, now) as session:
        await renew_recovery_codes(
            session, signed_in.operator_id, [code.code_hash for code in recovery_codes], now
        )
    return _shown_recovery_codes([code.value for code in recovery_codes])


async def _freshly_proved(request: Request) -> SignedInOperator:
    """What the dependency gives, for a route that an enrollment opens too."""
    return await require_fresh_proof(await require_operator_session(request))


def _enrollment_token(request: Request) -> str | None:
    settings: Settings = request.app.state.settings
    return token_in(request, enrollment_cookie(settings))


def _shown_authenticator(secret: bytes, settings: Settings, email: str) -> Response:
    authenticator = OperatorAuthenticator(
        secret=written_totp_secret(secret), uri=totp_uri(secret, settings.application_name, email)
    )
    return JSONResponse(authenticator.model_dump(), headers=NO_STORE)


def _shown_recovery_codes(codes: list[str], headers: dict[str, str] | None = None) -> Response:
    shown = OperatorRecoveryCodes(recovery_codes=tuple(codes))
    return JSONResponse(shown.model_dump(mode="json"), headers={**NO_STORE, **(headers or {})})
