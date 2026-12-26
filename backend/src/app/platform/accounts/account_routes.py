"""The account read routes: its address, its name and its sign-in methods (C02, ADR-0070, ADR-0072).

`GET /api/account` answers the address, whether it is verified, the display name and the
organization the account lands in (ADR-0054);
`GET /api/account/sign-in-methods` lists the password and the linked identity providers. Both
need a session and answer `401` without one. Nothing secret is read: no hash, no subject.
"""

import uuid
from typing import Annotated, Literal

from fastapi import Depends, Request, Response
from foundation_auth.account_view import read_account_view
from foundation_auth.reauthentication import CurrentSession
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.core.contract_route import api_router
from app.core.current_session import no_session_headers
from app.core.problem_codes import UNAUTHENTICATED
from app.core.problem_openapi import problem_responses
from app.core.problems import ProblemError
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.models import Profile
from app.platform.accounts.recent_authentication import NO_STORE, require_session
from app.platform.organizations.api import read_default_organization_id

router = api_router()


class AccountResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    email: str
    email_verified: bool
    # The name the person gave, empty until they do (it is not asked at sign-up).
    display_name: str | None
    # Where the interface opens; a hint for navigation, never a right (ADR-0054).
    default_organization_id: uuid.UUID


class SignInMethodResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    kind: Literal["password", "provider"]
    # The identity provider's issuer; empty for the password.
    issuer: str | None


class SignInMethodsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    methods: tuple[SignInMethodResponse, ...]


_NO_STORE_HEADER = {"Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}}}


@router.get(
    "/api/account",
    operation_id="account_get",
    responses={
        200: {"description": "The account.", "headers": _NO_STORE_HEADER},
        **problem_responses(UNAUTHENTICATED),
    },
)
async def get_account(
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> AccountResponse:
    async with unit_of_work(engine_of(request)) as session:
        view = await read_account_view(session, current.account_id)
        display_name = await session.scalar(
            select(Profile.display_name).where(Profile.account_id == current.account_id)
        )
        default_organization_id = await read_default_organization_id(session, current.account_id)
    # No organization: the account is being deleted, and its sessions have ended.
    if view is None or default_organization_id is None:
        raise ProblemError(UNAUTHENTICATED, headers=no_session_headers(request.app.state.settings))
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return AccountResponse(
        id=current.account_id,
        email=view.email,
        email_verified=view.email_verified,
        display_name=display_name,
        default_organization_id=default_organization_id,
    )


@router.get(
    "/api/account/sign-in-methods",
    operation_id="account_sign_in_methods_list",
    responses={
        200: {"description": "The sign-in methods.", "headers": _NO_STORE_HEADER},
        **problem_responses(UNAUTHENTICATED),
    },
)
async def list_sign_in_methods(
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> SignInMethodsResponse:
    async with unit_of_work(engine_of(request)) as session:
        view = await read_account_view(session, current.account_id)
    if view is None:
        raise ProblemError(UNAUTHENTICATED, headers=no_session_headers(request.app.state.settings))
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return SignInMethodsResponse(
        methods=tuple(
            SignInMethodResponse(
                id=m.id,
                kind="password" if m.is_password else "provider",
                issuer=None if m.is_password else m.issuer,
            )
            for m in view.methods
        )
    )
