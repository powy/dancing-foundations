"""How an invited operator enrolls: `/api/operator/auth` (ADR-0116, BKO-R7).

Three calls, in order. `invitations/accept` takes the emailed link's token and the enrollment
code together, uses both up, sets the password and starts the enrollment, which the browser
carries in a cookie of its own. `factors/totp` shows a new authenticator secret, and
`factors/totp/confirm` takes a first code of it, activates the operator and shows the ten recovery
codes once. The enrollment opens nothing else: until the last call the operator cannot sign in.
"""

from typing import Annotated

from fastapi import Request, Response
from foundation_auth.sessions import (
    SessionCookieSettings,
)
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.problem_codes import (
    INCORRECT_SECOND_FACTOR,
    INVALID_INVITATION,
    OPERATOR_SESSION_REQUIRED,
)
from app.core.problem_openapi import problem_responses

router = api_router()

NO_STORE = {"Cache-Control": "no-store"}
# Far above what either secret needs; a longer one is refused before anything is hashed.
MAX_SECRET_LENGTH = 1024


class OperatorInvitationAcceptRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # The `token` of the link's fragment, which the page reads and sends here (ADR-0050).
    token: Annotated[str, Field(max_length=MAX_SECRET_LENGTH)]
    # The code the inviter was shown, given to the person by another way than the email.
    enrollment_code: Annotated[str, Field(max_length=MAX_SECRET_LENGTH)]
    password: str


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


def enrollment_cookie(settings: Settings) -> SessionCookieSettings:
    """The cookie that carries an enrollment: that of ADR-0114, under a name of its own."""
    secure = settings.session_cookie_secure
    name = "__Host-operator-enrollment" if secure else "operator-enrollment"
    return SessionCookieSettings(name, secure, same_site="Strict")


@router.post(
    "/api/operator/auth/invitations/accept",
    operation_id="operator_invitation_accept",
    status_code=204,
    response_class=Response,
    # 400: one answer whether the link or the code is wrong, used or expired.
    responses={
        204: {"description": "The password is set; the cookie carries the enrollment."},
        **problem_responses(INVALID_INVITATION),
    },
)
async def accept(body: OperatorInvitationAcceptRequest, request: Request) -> Response:
    raise NotImplementedError


@router.post(
    "/api/operator/auth/factors/totp",
    operation_id="operator_totp_enroll",
    # 401: no enrollment is open: never started, finished, or older than its lifetime.
    responses=problem_responses(OPERATOR_SESSION_REQUIRED),
)
async def enroll_totp(request: Request, response: Response) -> OperatorAuthenticator:
    raise NotImplementedError


@router.post(
    "/api/operator/auth/factors/totp/confirm",
    operation_id="operator_totp_confirm",
    response_model=OperatorRecoveryCodes,
    # 403: the code is wrong, or no authenticator was asked for.
    responses=problem_responses(OPERATOR_SESSION_REQUIRED, INCORRECT_SECOND_FACTOR),
)
async def confirm_totp(body: OperatorAuthenticatorConfirmRequest, request: Request) -> Response:
    raise NotImplementedError
