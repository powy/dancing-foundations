"""How an invited operator enrolls: `/api/operator/auth` (ADR-0116, BKO-R7).

Three calls, in order. `invitations/accept` takes the emailed link's token and the enrollment
code together, uses both up, sets the password and starts the enrollment, which the browser
carries in a cookie of its own. `factors/totp` shows a new authenticator secret, and
`factors/totp/confirm` takes a first code of it, activates the operator and shows the ten recovery
codes once. The enrollment opens nothing else: until the last call the operator cannot sign in.
"""

from typing import Annotated

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.password_policy import password_faults
from foundation_auth.second_factor import (
    TotpEncryptionKey,
    issue_recovery_codes,
    issue_totp_secret,
    totp_uri,
    written_totp_secret,
)
from foundation_auth.sessions import (
    SessionCookieSettings,
    clear_cookie_header,
    cookie_token,
    set_cookie_header,
)
from foundation_auth.tokens import issue_token
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.form_errors import password_error, refuse_fields
from app.core.problem_codes import (
    INCORRECT_SECOND_FACTOR,
    INVALID_INVITATION,
    OPERATOR_SESSION_REQUIRED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.process import password_hashing_of
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.operators.enrollment import (
    ENROLLMENT_LIFETIME,
    IncorrectCode,
    InvitationAccepted,
    InvitationNotUsable,
    InvitationSecrets,
    NoEnrollment,
    OperatorEnrolled,
    accept_invitation,
    confirm_authenticator,
    invitation_is_usable,
    replace_authenticator,
)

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


def enrollment_token(request: Request) -> str | None:
    """The token of the enrollment cookie, with a cookie split in several headers made one."""
    settings: Settings = request.app.state.settings
    header = "; ".join(request.headers.getlist("cookie")) or None
    return cookie_token(header, enrollment_cookie(settings))


def totp_key_of(settings: Settings) -> TotpEncryptionKey:
    key = settings.operator_totp_key_bytes()
    assert key is not None  # noqa: S101 - the backoffice does not start without it
    return TotpEncryptionKey(key)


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
    settings: Settings = request.app.state.settings
    # First: a password to choose again must not cost the person their invitation.
    faults = password_faults(body.password, settings.password_minimum_length)
    if faults:
        return refuse_fields(*(password_error(fault) for fault in faults))
    secrets = InvitationSecrets(body.token, body.enrollment_code)
    engine = engine_of(request)
    # First block: only read, so secrets that open nothing cost no hash.
    async with unit_of_work(engine) as session:
        usable = await invitation_is_usable(session, secrets, utc_now())
    if not usable:
        return problem(INVALID_INVITATION)
    password_hash = await password_hashing_of(request).hash(body.password)

    enrollment = issue_token()
    async with unit_of_work(engine) as session:
        outcome = await accept_invitation(
            session, secrets, password_hash, enrollment.token_hash, utc_now()
        )
    match outcome:
        case InvitationAccepted():
            max_age = int(ENROLLMENT_LIFETIME.total_seconds())
            cookie = set_cookie_header(enrollment_cookie(settings), enrollment.value, max_age)
            return Response(status_code=204, headers={**NO_STORE, "Set-Cookie": cookie})
        case InvitationNotUsable():
            return problem(INVALID_INVITATION)


@router.post(
    "/api/operator/auth/factors/totp",
    operation_id="operator_totp_enroll",
    # 401: no enrollment is open: never started, finished, or older than its lifetime.
    response_model=OperatorAuthenticator,
    responses=problem_responses(OPERATOR_SESSION_REQUIRED),
)
async def enroll_totp(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    # The fixed secret of development and tests, when it is set (BKO-D43).
    secret = settings.operator_fixed_totp_secret_bytes() or issue_totp_secret()
    async with unit_of_work(engine_of(request)) as session:
        outcome = await replace_authenticator(
            session, enrollment_token(request), secret, totp_key_of(settings), utc_now()
        )
    if isinstance(outcome, NoEnrollment):
        return problem(OPERATOR_SESSION_REQUIRED)
    authenticator = OperatorAuthenticator(
        secret=written_totp_secret(secret),
        uri=totp_uri(secret, settings.application_name, outcome.email),
    )
    return JSONResponse(authenticator.model_dump(), headers=NO_STORE)


@router.post(
    "/api/operator/auth/factors/totp/confirm",
    operation_id="operator_totp_confirm",
    response_model=OperatorRecoveryCodes,
    # 403: the code is wrong, or no authenticator was asked for.
    responses=problem_responses(OPERATOR_SESSION_REQUIRED, INCORRECT_SECOND_FACTOR),
)
async def confirm_totp(body: OperatorAuthenticatorConfirmRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    recovery_codes = issue_recovery_codes()
    async with unit_of_work(engine_of(request)) as session:
        outcome = await confirm_authenticator(
            session,
            enrollment_token(request),
            body.code,
            totp_key_of(settings),
            [code.code_hash for code in recovery_codes],
            utc_now(),
        )
    match outcome:
        case OperatorEnrolled():
            shown = OperatorRecoveryCodes(
                recovery_codes=tuple(code.value for code in recovery_codes)
            )
            cleared = clear_cookie_header(enrollment_cookie(settings))
            return JSONResponse(
                shown.model_dump(mode="json"), headers={**NO_STORE, "Set-Cookie": cleared}
            )
        case NoEnrollment():
            return problem(OPERATOR_SESSION_REQUIRED)
        case IncorrectCode():
            return problem(INCORRECT_SECOND_FACTOR)
