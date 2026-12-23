"""Sign in, re-authenticate and link through an external OpenID Connect provider (ADR-0070).

The generic adapter of ADR-0017.

Off unless `APP_OIDC_ISSUER`, `APP_OIDC_CLIENT_ID` and `APP_OIDC_CLIENT_SECRET` are set: every
route here then answers `404`, as a route that does not exist (the routes stay in the OpenAPI
document, so the generated client does not depend on the configuration).

- `POST /api/auth/oidc/sign-in`, `POST /api/auth/oidc/reauthenticate` and `POST /api/auth/oidc/link`
  start an exchange and answer the address of the provider the browser goes to. They are `POST`s,
  so the CSRF check of every unsafe request applies; the second needs a usable session and the
  third a session with a recent proof of identity (ADR-0070): linking a provider is explicit, and
  both sides are proven.
- `GET /api/auth/oidc/callback` is where the provider returns, the one `GET` that creates a
  session (ADR-0018). It always answers a redirect: to the main page when the person is signed in
  (or has re-authenticated), to the sign-in page otherwise. The reason of a refusal is logged and
  never sent: the browser learns nothing an attacker could use. A sign-in whose subject no account
  holds creates no account: when the provider says the announced address is verified, that address
  gets one email with a single-use link (or the notice that it has an account), and the person is
  sent to the sign-in page with the same message either way (`oidc_sign_up_routes.py` completes
  it). A linking returns to the sign-in methods page.

The code is exchanged at the provider with no transaction open (rule 4): the exchange is consumed
and committed first, so a return that is replayed finds nothing, then the provider is called, then
a second block writes the session or the proof.
"""

import logging
import uuid
from datetime import timedelta
from typing import Annotated, assert_never

from fastapi import Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from foundation_auth.emails import normalize_email
from foundation_auth.oidc import (
    Expected,
    Identity,
    Purpose,
    Refusal,
    TokenRefused,
    authorization_url,
    check_recent_authentication,
    validate_id_token,
)
from foundation_auth.oidc_sign_up import (
    ProviderAddressNotUsable,
    ProviderSignUpAnswered,
    ProviderSignUpAsked,
    request_provider_sign_up,
)
from foundation_auth.oidc_store import (
    Exchange,
    OidcLinked,
    OidcNotLinked,
    OidcNotSignedIn,
    OidcSignedIn,
    begin_exchange,
    consume_exchange,
    record_oidc_link,
    record_oidc_reauthentication,
    record_oidc_refused,
    record_oidc_sign_in,
)
from foundation_auth.rate_limit import Limited, Operation
from foundation_auth.reauthentication import (
    CurrentSession,
    ReauthenticationRefused,
    find_current_session,
)
from foundation_auth.sessions import (
    SessionCookieSettings,
    clear_cookie_header,
    cookie_token,
    set_cookie_header,
)
from foundation_auth.sign_in import Occasion, OpenSession
from foundation_auth.tokens import issue_token
from pydantic import BaseModel, ConfigDict

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import require_recent_authentication, session_token_of
from app.core.flags import SIGN_UP
from app.core.problem_codes import (
    REAUTHENTICATION_REQUIRED,
    SERVICE_UNAVAILABLE,
    TOO_MANY_REQUESTS,
    UNAUTHENTICATED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.auth_emails import OutboxEmails
from app.platform.accounts.oidc.adapter import OidcAdapter, ProviderError
from app.platform.accounts.rate_limiting import count_attempt, too_many_requests
from app.platform.accounts.routes import email_context
from app.platform.accounts.sign_in_routes import NO_STORE
from app.platform.email.api import is_sendable_address

logger = logging.getLogger(__name__)

SIGN_IN_PAGE = "/sign-in?error=oidc"
# A new person is told, in the same words whether or not the address has an account, to look in
# the mailbox of the address their provider announced (ADR-0070 point 4).
CHECK_EMAIL_PAGE = "/sign-in?oidc=check-email"
SIGN_IN_METHODS_PAGE = "/account/sign-in-methods"
LINKED_PAGE = f"{SIGN_IN_METHODS_PAGE}?linked=oidc"
LINK_REFUSED_PAGE = f"{SIGN_IN_METHODS_PAGE}?error=oidc-link"
HOME_PAGE = "/"
# The longest `code` and `state` a return can carry: longer is not ours (a code is opaque and the
# provider's, a `state` is 43 characters).
MAX_CODE_LENGTH = 2048
MAX_STATE_LENGTH = 64
# The cookie that binds an exchange to the browser that started it: HttpOnly, `Lax` (the return is
# a top-level navigation), alive as long as the exchange.
BINDING_COOKIE_LIFETIME_SECONDS = 600


def binding_cookie(settings: Settings) -> SessionCookieSettings:
    """The binding cookie: `__Host-oidc` where the session cookie is `__Host-session`."""
    prefix = "__Host-" if settings.session_cookie_secure else ""
    return SessionCookieSettings(name=f"{prefix}oidc", secure=settings.session_cookie_secure)


def sign_up_cookie(settings: Settings) -> SessionCookieSettings:
    """The cookie that binds the link of a provider sign-up to the browser that signed in: it
    lives as long as the link, and `__Host-oidc-sign-up` where the session cookie is `__Host-`."""
    prefix = "__Host-" if settings.session_cookie_secure else ""
    return SessionCookieSettings(
        name=f"{prefix}oidc-sign-up", secure=settings.session_cookie_secure
    )


def require_oidc(request: Request) -> OidcAdapter:
    """The adapter, or `404` while no provider is configured."""
    adapter: OidcAdapter | None = getattr(request.app.state, "oidc", None)
    if adapter is None:
        raise HTTPException(status_code=404)
    return adapter


router = api_router(dependencies=[Depends(require_oidc)])


class OidcAuthorization(BaseModel):
    model_config = ConfigDict(frozen=True)

    authorization_url: str


@router.post(
    "/api/auth/oidc/sign-in",
    operation_id="auth_oidc_start_sign_in",
    response_model=OidcAuthorization,
    responses=problem_responses(TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE),
)
async def start_sign_in(
    request: Request, adapter: Annotated[OidcAdapter, Depends(require_oidc)]
) -> Response:
    # Every start writes a row: counted by the client's address like a sign-in (ADR-0085).
    decision = await count_attempt(request, Operation.SIGN_IN, None)
    if isinstance(decision, Response):
        return decision
    if isinstance(decision, Limited):
        return too_many_requests(decision)
    return await _start(request, adapter, Purpose.SIGN_IN, None)


@router.post(
    "/api/auth/oidc/reauthenticate",
    operation_id="auth_oidc_start_reauthentication",
    response_model=OidcAuthorization,
    responses=problem_responses(UNAUTHENTICATED, TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE),
)
async def start_reauthentication(
    request: Request, adapter: Annotated[OidcAdapter, Depends(require_oidc)]
) -> Response:
    settings: Settings = request.app.state.settings
    # Every start writes a row and calls the provider: counted like a sign-in's (ADR-0085).
    decision = await count_attempt(request, Operation.SIGN_IN, None)
    if isinstance(decision, Response):
        return decision
    if isinstance(decision, Limited):
        return too_many_requests(decision)
    async with unit_of_work(engine_of(request)) as session:
        current = await find_current_session(
            session, session_token_of(request, settings), utc_now(), settings.session_lifetimes()
        )
    if current is None:
        return problem(UNAUTHENTICATED, headers=NO_STORE)
    return await _start(request, adapter, Purpose.REAUTHENTICATE, current.session_id)


@router.post(
    "/api/auth/oidc/link",
    operation_id="auth_oidc_start_link",
    response_model=OidcAuthorization,
    responses=problem_responses(
        UNAUTHENTICATED, REAUTHENTICATION_REQUIRED, TOO_MANY_REQUESTS, SERVICE_UNAVAILABLE
    ),
)
async def start_link(
    request: Request,
    adapter: Annotated[OidcAdapter, Depends(require_oidc)],
    current: Annotated[CurrentSession, Depends(require_recent_authentication)],
) -> Response:
    # Every start writes a row and calls the provider: counted like a sign-in's (ADR-0085).
    decision = await count_attempt(request, Operation.SIGN_IN, None)
    if isinstance(decision, Response):
        return decision
    if isinstance(decision, Limited):
        return too_many_requests(decision)
    return await _start(request, adapter, Purpose.LINK, current.session_id)


async def _start(
    request: Request, adapter: OidcAdapter, purpose: Purpose, session_id: uuid.UUID | None
) -> Response:
    settings: Settings = request.app.state.settings
    # The provider is read first, with no transaction open; the row is written after.
    try:
        provider = await adapter.provider()
    except ProviderError:
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
    async with unit_of_work(engine_of(request)) as session:
        started = await begin_exchange(
            session,
            purpose=purpose,
            session_id=session_id,
            now=utc_now(),
        )
    address = authorization_url(
        provider,
        started,
        purpose,
        timedelta(seconds=settings.reauthentication_max_age_seconds),
    )
    cookie = set_cookie_header(
        binding_cookie(settings), started.browser, BINDING_COOKIE_LIFETIME_SECONDS
    )
    return JSONResponse(
        OidcAuthorization(authorization_url=address).model_dump(),
        headers={"Set-Cookie": cookie, **NO_STORE},
    )


def _redirect(
    settings: Settings, path: str, *, cookie: str | None = None, spent: bool = True
) -> Response:
    # `APP_PUBLIC_URL` is set whenever a provider is (settings validation).
    response = RedirectResponse(
        f"{settings.public_url}{path}", status_code=302, headers=dict(NO_STORE)
    )
    # The binding cookie has done its work once its exchange is consumed, whatever the outcome; a
    # return that found no exchange leaves it, so a forged one cannot break a sign-in under way.
    # The session cookie, if any, is the second `Set-Cookie`.
    if spent:
        response.headers.append("Set-Cookie", clear_cookie_header(binding_cookie(settings)))
    if cookie is not None:
        response.headers.append("Set-Cookie", cookie)
    return response


@router.get(
    "/api/auth/oidc/callback",
    operation_id="auth_oidc_callback",
    status_code=302,
    response_class=Response,
    responses={
        302: {
            "description": (
                "Always a redirect: to the main page when the person is signed in or has "
                "re-authenticated, to the sign-in methods page after a linking that came back "
                "in its session, to the sign-in page otherwise (with a notice when an email "
                "was sent to the address the provider announced)."
            )
        }
    },
)
async def callback(
    request: Request,
    adapter: Annotated[OidcAdapter, Depends(require_oidc)],
    code: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    error: Annotated[str | None, Query()] = None,
) -> Response:
    settings: Settings = request.app.state.settings
    engine = engine_of(request)
    # A value longer than any we or a provider make is not a return of ours: refused like any
    # other, as a redirect (the callback never answers with anything else).
    too_long = (
        len(state or "") > MAX_STATE_LENGTH
        or len(code or "") > MAX_CODE_LENGTH
        or len(error or "") > MAX_CODE_LENGTH
    )
    if state is None or too_long:
        logger.warning("an identity provider return with no usable state was refused")
        return _redirect(settings, SIGN_IN_PAGE, spent=False)

    # First block: the exchange is consumed and committed, whatever follows.
    async with unit_of_work(engine) as session:
        exchange = await consume_exchange(
            session,
            state,
            cookie_token(
                "; ".join(request.headers.getlist("cookie")) or None, binding_cookie(settings)
            ),
            utc_now(),
        )
    if exchange is None:
        logger.warning("an identity provider return with an unknown or used state was refused")
        return _redirect(settings, SIGN_IN_PAGE, spent=False)

    # Between the blocks: the provider's answer, checked.
    identity = await _identity_of(adapter, settings, exchange, code=code, error=error)
    if isinstance(identity, TokenRefused):
        logger.warning("an identity provider return was refused: %s", identity.reason.value)
        async with unit_of_work(engine) as session:
            await record_oidc_refused(
                session, exchange.purpose, Occasion(utc_now(), current_request_id.get())
            )
        return _redirect(settings, SIGN_IN_PAGE)

    # Second block: the session or the proof.
    now = utc_now()
    occasion = Occasion(now=now, request_id=current_request_id.get())
    match exchange.purpose:
        case Purpose.SIGN_IN:
            return await _finish_sign_in(request, settings, identity, occasion)
        case Purpose.REAUTHENTICATE:
            return await _finish_reauthentication(request, settings, exchange, identity, occasion)
        case Purpose.LINK:
            return await _finish_link(request, settings, exchange, identity, occasion)
        case unreachable:
            assert_never(unreachable)


async def _identity_of(
    adapter: OidcAdapter,
    settings: Settings,
    exchange: Exchange,
    *,
    code: str | None,
    error: str | None,
) -> Identity | TokenRefused:
    if error is not None or code is None:
        # The person denied access, or the provider failed: no code to exchange.
        return TokenRefused(Refusal.MALFORMED)
    try:
        answer = await adapter.answer_to(code, exchange.code_verifier)
    except ProviderError:
        return TokenRefused(Refusal.MALFORMED)
    issuer = settings.oidc_issuer
    client_id = settings.oidc_client_id
    if issuer is None or client_id is None:  # pragma: no cover - the adapter exists only when set
        return TokenRefused(Refusal.MALFORMED)
    now = utc_now()
    identity = validate_id_token(
        answer.id_token,
        answer.keys,
        Expected(issuer=issuer, client_id=client_id, nonce=exchange.nonce, now=now),
    )
    if isinstance(identity, TokenRefused) or exchange.purpose is Purpose.SIGN_IN:
        return identity
    # A re-authentication counts only if the person really authenticated again, just now.
    refusal = check_recent_authentication(
        identity,
        exchange_created_at=exchange.created_at,
        now=now,
        max_age=timedelta(seconds=settings.reauthentication_max_age_seconds),
    )
    return identity if refusal is None else refusal


async def _finish_sign_in(
    request: Request, settings: Settings, identity: Identity, occasion: Occasion
) -> Response:
    issuer = settings.oidc_issuer
    if issuer is None:  # pragma: no cover - the adapter exists only when set
        return _redirect(settings, SIGN_IN_PAGE)
    async with unit_of_work(engine_of(request)) as session:
        outcome = await record_oidc_sign_in(
            session,
            issuer=issuer,
            identity=identity,
            occasion=occasion,
            opening=OpenSession(
                lifetimes=settings.session_lifetimes(),
                previous_token=session_token_of(request, settings),
            ),
        )
    match outcome:
        case OidcSignedIn():
            max_age = int((outcome.started.expires_at - occasion.now).total_seconds())
            cookie = set_cookie_header(
                settings.session_cookie(), outcome.started.token.value, max_age
            )
            return _redirect(settings, HOME_PAGE, cookie=cookie)
        case OidcNotSignedIn():
            logger.warning("an identity provider sign-in matched no account: %s", outcome.reason)
            if outcome.reason == "unknown_subject":
                return await _ask_for_sign_up(request, settings, issuer, identity)
            return _redirect(settings, SIGN_IN_PAGE)
        case unreachable:
            assert_never(unreachable)


async def _finish_reauthentication(
    request: Request,
    settings: Settings,
    exchange: Exchange,
    identity: Identity,
    occasion: Occasion,
) -> Response:
    issuer = settings.oidc_issuer
    if issuer is None or exchange.session_id is None:  # pragma: no cover - checked by the table
        return _redirect(settings, SIGN_IN_PAGE)
    async with unit_of_work(engine_of(request)) as session:
        # The return must come back in the session it started from: otherwise someone holding a
        # session could have its owner sign in again for them (ADR-0070, point 1).
        current = await find_current_session(
            session,
            session_token_of(request, settings),
            occasion.now,
            settings.session_lifetimes(),
        )
        if current is None or current.session_id != exchange.session_id:
            await record_oidc_refused(session, Purpose.REAUTHENTICATE, occasion)
            return _redirect(settings, SIGN_IN_PAGE)
        outcome = await record_oidc_reauthentication(
            session,
            session_id=exchange.session_id,
            issuer=issuer,
            identity=identity,
            occasion=occasion,
        )
    if isinstance(outcome, ReauthenticationRefused):
        return _redirect(settings, SIGN_IN_PAGE)
    return _redirect(settings, HOME_PAGE)


async def _ask_for_sign_up(
    request: Request, settings: Settings, issuer: str, identity: Identity
) -> Response:
    """A subject no account holds: the announced address gets its one email, or nothing."""
    # FLAG-CLEANUP(sign_up): drop the test of the flag; sign-up through a provider is always on.
    if SIGN_UP.name not in settings.enabled_flags or settings.public_url is None:
        return _redirect(settings, SIGN_IN_PAGE)
    address = None if identity.email is None else normalize_email(identity.email)
    if address is None or not identity.email_verified or not is_sendable_address(address):
        logger.warning("an identity provider announced no usable verified address: no email sent")
        return _redirect(settings, SIGN_IN_PAGE)
    # Like a password sign-up, every email is counted by its address (ADR-0085); over the limit
    # nothing is sent and the answer is the same, so it tells nobody anything.
    decision = await count_attempt(request, Operation.SIGN_UP, address)
    if isinstance(decision, Response):
        return _redirect(settings, SIGN_IN_PAGE)
    if isinstance(decision, Limited):
        return _redirect(settings, CHECK_EMAIL_PAGE)
    # The link must be used in the browser that signed in: it holds the other half of the pair.
    browser = issue_token()
    lifetime = settings.sign_up_link_lifetime_seconds
    async with unit_of_work(engine_of(request)) as session:
        outcome = await request_provider_sign_up(
            session,
            OutboxEmails(email_context(settings, settings.public_url)),
            ProviderSignUpAsked(
                issuer=issuer,
                identity=identity,
                language=settings.enabled_locales[0],
                browser_hash=browser.token_hash,
            ),
            utc_now(),
            timedelta(seconds=lifetime),
        )
    match outcome:
        case ProviderSignUpAnswered():
            cookie = set_cookie_header(sign_up_cookie(settings), browser.value, lifetime)
            return _redirect(settings, CHECK_EMAIL_PAGE, cookie=cookie)
        case ProviderAddressNotUsable():
            logger.warning("an identity provider announced no verified address: no email sent")
            return _redirect(settings, SIGN_IN_PAGE)
        case unreachable:
            assert_never(unreachable)


async def _finish_link(
    request: Request,
    settings: Settings,
    exchange: Exchange,
    identity: Identity,
    occasion: Occasion,
) -> Response:
    issuer = settings.oidc_issuer
    if issuer is None or exchange.session_id is None:  # pragma: no cover - checked by the table
        return _redirect(settings, LINK_REFUSED_PAGE)
    async with unit_of_work(engine_of(request)) as session:
        # As for a re-authentication: the return must come back in the session it started from.
        current = await find_current_session(
            session,
            session_token_of(request, settings),
            occasion.now,
            settings.session_lifetimes(),
        )
        if current is None or current.session_id != exchange.session_id:
            await record_oidc_refused(session, Purpose.LINK, occasion)
            return _redirect(settings, SIGN_IN_PAGE)
        outcome = await record_oidc_link(
            session,
            session_id=exchange.session_id,
            issuer=issuer,
            identity=identity,
            occasion=occasion,
            max_age=timedelta(seconds=settings.reauthentication_max_age_seconds),
        )
    match outcome:
        case OidcLinked():
            return _redirect(settings, LINKED_PAGE)
        case OidcNotLinked():
            logger.warning("an identity provider link was refused: %s", outcome.reason)
            return _redirect(settings, LINK_REFUSED_PAGE)
        case unreachable:
            assert_never(unreachable)
