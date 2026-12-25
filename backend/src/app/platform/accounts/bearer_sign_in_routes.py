"""The bearer sign-in route, for a client that is not a browser (ADR-0107).

`POST /api/auth/sign-in/bearer` checks the password as the cookie route does, with the same limits
and refusals (`sign_in_with_password`), and returns the session's token in its answer instead of a
cookie. It answers `404` unless `APP_BEARER_SESSIONS_ENABLED` is on: an application with no such
client never hands a token to a script. The route stays in the API document either way.

A session cookie the request carried is left alone: this answer could not clear it.
"""

from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse
from foundation_auth.session_store import BearerClient
from foundation_auth.sessions import BEARER_TRANSPORT
from foundation_auth.sign_in import OpenSession
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.clock import format_instant
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.problem_codes import (
    NOT_FOUND,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
    UNAUTHENTICATED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import ProblemError
from app.platform.accounts.sign_in_routes import NO_STORE, SignInRequest, sign_in_with_password


def require_bearer_sessions(request: Request) -> None:
    """`404` while bearer sessions are off, as for a route that does not exist."""
    settings: Settings = request.app.state.settings
    if not settings.bearer_sessions_enabled:
        raise ProblemError(NOT_FOUND)


router = api_router(dependencies=[Depends(require_bearer_sessions)])

# As long as the database accepts (`ck_sessions_client_name_length`).
MAX_CLIENT_NAME_LENGTH = 100
ClientName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_CLIENT_NAME_LENGTH,
        pattern=r"^[^\x00-\x1f\x7f]*$",
    ),
    Field(description="The platform and device model, such as `Pixel 9, Android 16`."),
]
Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class BearerSignInRequest(SignInRequest):
    client_name: ClientName


class BearerSession(BaseModel):
    """The session's token, sent this once, with the account the cookie route answers."""

    model_config = ConfigDict(frozen=True)

    token: Annotated[str, Field(repr=False)]
    expires_at: Instant
    account_id: str
    email: str


@router.post(
    "/api/auth/sign-in/bearer",
    operation_id="auth_sign_in_bearer",
    response_model=BearerSession,
    responses=problem_responses(UNAUTHENTICATED, NOT_FOUND, TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE),
)
async def sign_in_bearer(body: BearerSignInRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    opening = OpenSession(
        lifetimes=settings.session_lifetimes(BEARER_TRANSPORT),
        previous_token=None,
        bearer_client=BearerClient(name=body.client_name),
    )
    signed_in = await sign_in_with_password(request, body, opening)
    if isinstance(signed_in, Response):
        return signed_in
    issued = BearerSession(
        token=signed_in.session.token.value,
        expires_at=format_instant(signed_in.session.expires_at),
        account_id=str(signed_in.account_id),
        email=signed_in.address,
    )
    return JSONResponse(issued.model_dump(), headers=NO_STORE)
