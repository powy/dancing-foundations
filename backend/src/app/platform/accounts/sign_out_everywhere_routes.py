"""The sign-out-everywhere route: end every session of the account (C02, ADR-0018).

`POST /api/auth/sign-out-everywhere` ends, on the server, every session of the account of the
request's session, that one included, and clears the cookie. It answers `204`, and `401` when the
request has no usable session: unlike a sign-out, there is no account to act on without one. It
asks for no recent proof of identity, since it only takes access away. CSRF is checked before
routing, like every request that changes state.
"""

from typing import Annotated

from fastapi import Depends, Request, Response
from foundation_auth.reauthentication import CurrentSession
from foundation_auth.sessions import clear_cookie_header
from foundation_auth.sign_in import Occasion, sign_out_everywhere

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.problem_codes import UNAUTHENTICATED
from app.core.problem_openapi import problem_responses
from app.core.request_id import current_request_id
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.recent_authentication import require_session
from app.platform.accounts.sign_in_routes import NO_STORE

# No release flag, like sign-in: a session needs an account, and only sign-up (behind `sign_up`)
# makes one.
router = api_router()


@router.post(
    "/api/auth/sign-out-everywhere",
    operation_id="auth_sign_out_everywhere",
    status_code=204,
    response_class=Response,
    responses={
        204: {"description": "Every session of the account is ended and the cookie cleared."},
        **problem_responses(UNAUTHENTICATED),
    },
)
async def sign_out_everywhere_route(
    request: Request, current: Annotated[CurrentSession, Depends(require_session)]
) -> Response:
    settings: Settings = request.app.state.settings
    async with unit_of_work(engine_of(request)) as session:
        await sign_out_everywhere(
            session, current.account_id, Occasion(utc_now(), current_request_id.get())
        )
    return Response(
        status_code=204,
        headers={"Set-Cookie": clear_cookie_header(settings.session_cookie()), **NO_STORE},
    )
