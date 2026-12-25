"""How an invited operator starts to enroll: `/api/operator/auth` (ADR-0116, BKO-R7).

Three calls, in order. `invitations/accept` takes the emailed link's token and the enrollment
code together, uses both up, sets the password and starts the enrollment, which the browser
carries in a cookie of its own. The two of the authenticator, in `factor_routes.py`, end it. The
enrollment opens nothing else: until the last call the operator cannot sign in.
"""

from typing import Annotated

from fastapi import Request, Response
from foundation_auth.password_policy import password_faults
from foundation_auth.second_factor import TotpEncryptionKey
from foundation_auth.sessions import set_cookie_header
from foundation_auth.tokens import issue_token
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.form_errors import password_error, refuse_fields
from app.core.problem_codes import INVALID_INVITATION
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.process import password_hashing_of
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.operators.cookies import enrollment_cookie
from app.platform.operators.enrollment import (
    ENROLLMENT_LIFETIME,
    InvitationAccepted,
    InvitationNotUsable,
    InvitationSecrets,
    accept_invitation,
    invitation_is_usable,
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
