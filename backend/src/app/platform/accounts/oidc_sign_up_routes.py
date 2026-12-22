"""Complete a sign-up that began at an identity provider (C02, C09, ADR-0070 point 4).

The link an address got after its first arrival through a provider leads to a page that asks for
the terms; this route consumes the link and creates the account with the provider's sign-in
method, its profile, its personal organization and the acceptance of the terms, and signs the
person in. The account has no password: it can add one later, or sign in again at the provider.
Off with the provider (`404`) and with the release flag of sign-up, like the routes it completes.
"""

import datetime as dt
import uuid

from fastapi import Depends, Request, Response
from foundation_auth.oidc_sign_up import ProviderSignUpCompletion, complete_provider_sign_up
from foundation_auth.sessions import clear_cookie_header, cookie_token
from foundation_auth.sign_up import SignUpCompleted, SignUpOutcome
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.flags import SIGN_UP, require_flag
from app.core.problem_codes import CONFLICT, FIELD_INVALID_CHOICE, INVALID_LINK
from app.core.problem_openapi import problem_responses
from app.core.request_id import current_request_id
from app.core.unit_of_work import RollBack, engine_of, unit_of_work
from app.platform.accounts.oidc_routes import require_oidc, sign_up_cookie
from app.platform.accounts.profiles import create_profile
from app.platform.accounts.routes import (
    AccountCreated,
    ProviderSignUpCompleteRequest,
    answer_for,
    invalid_field,
    refuse_fields,
)
from app.platform.accounts.terms import is_current_version, record_acceptance
from app.platform.organizations.api import create_personal_organization

# FLAG-CLEANUP(sign_up): drop the dependency on the flag, with the flag.
router = api_router(dependencies=[Depends(require_oidc), Depends(require_flag(SIGN_UP))])


@router.post(
    "/api/auth/oidc/sign-up/complete",
    operation_id="auth_oidc_sign_up_complete",
    status_code=201,
    response_model=AccountCreated,
    # 400: the link is unknown, used, expired, for another browser, or its sign-in method is held
    # since it was sent; 409: an account with the address appeared since the link was sent.
    responses=problem_responses(INVALID_LINK, CONFLICT),
)
async def complete(body: ProviderSignUpCompleteRequest, request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if not is_current_version(body.terms_version, settings.terms_version):
        return refuse_fields(invalid_field("terms_version", FIELD_INVALID_CHOICE.code))

    now = utc_now()
    outcome: SignUpOutcome

    async def on_account_created(
        on: AsyncSession, account_id: uuid.UUID, created_at: dt.datetime
    ) -> None:
        await record_acceptance(on, account_id, settings.terms_version, created_at)
        await create_profile(on, account_id, created_at)
        await create_personal_organization(on, account_id, created_at)

    # One block, every write together. Only a completed sign-up commits. No password is hashed,
    # so a dead link costs nothing more than the lookup.
    async with unit_of_work(engine_of(request)) as session:
        outcome = await complete_provider_sign_up(
            session,
            ProviderSignUpCompletion(
                token_value=body.token,
                browser_value=cookie_token(
                    "; ".join(request.headers.getlist("cookie")) or None, sign_up_cookie(settings)
                ),
                request_id=current_request_id.get(),
            ),
            now,
            settings.session_lifetimes(),
            on_account_created,
        )
        if not isinstance(outcome, SignUpCompleted):
            raise RollBack
    response = answer_for(outcome, settings, now)
    # The binding has done its work once the account exists; a refused try leaves it, so the
    # right link stays usable in the right browser (CASE-AUTH-027).
    if isinstance(outcome, SignUpCompleted):
        response.headers.append("Set-Cookie", clear_cookie_header(sign_up_cookie(settings)))
    return response
