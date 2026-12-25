"""The session of a request, by cookie or bearer token: the one reading every dependency shares.

It lives in `core` because both the accounts' routes and the organizations' need it, and a
platform module may not import a sibling that imports it back (ADR-0003). It also holds the
dependency that asks for a recent proof of identity (ADR-0070), for the same reason. The refusals
are raised, since a dependency cannot return a value to the route (ADR-0091).
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import assert_never

from fastapi import Request
from foundation_auth.reauthentication import CurrentSession, find_current_session
from foundation_auth.sessions import (
    BEARER_TRANSPORT,
    COOKIE_TRANSPORT,
    BearerAndCookie,
    BearerCredentials,
    CookieSession,
    Transport,
    is_recent,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.problem_codes import REAUTHENTICATION_REQUIRED, UNAUTHENTICATED
from app.core.problems import ProblemError
from app.core.session_guard import credentials_of
from app.core.unit_of_work import engine_of, unit_of_work

NO_STORE = {"Cache-Control": "no-store"}


@dataclass(frozen=True)
class SessionToken:
    """The token a request carries (`None`: none), with the transport it came by.

    The two go together to the database: a token stands for a session only on the transport the
    session was opened for (ADR-0107).
    """

    value: str | None = field(repr=False)
    transport: Transport


def presented_token_of(request: Request, settings: Settings) -> SessionToken:
    """The token the request carries, whether or not bearer sessions are on.

    For the sign-out alone, which ends a session and opens nothing; every other reader takes
    `session_token_of`.
    """
    credentials = credentials_of(request.headers, settings.session_cookie())
    match credentials:
        case CookieSession(token=value):
            return SessionToken(value, COOKIE_TRANSPORT)
        case BearerCredentials(token=value):
            return SessionToken(value, BEARER_TRANSPORT)
        case BearerAndCookie():  # refused before routing (`core/session_guard.py`)
            return SessionToken(None, COOKIE_TRANSPORT)
        case _ as unreachable:
            assert_never(unreachable)


def session_token_of(request: Request, settings: Settings) -> SessionToken:
    """The token that can stand for a session, by cookie or `Authorization` header (ADR-0107).

    A bearer token is read only while bearer sessions are on: turning them off refuses the tokens
    already issued.
    """
    token = presented_token_of(request, settings)
    if token.transport == BEARER_TRANSPORT and not settings.bearer_sessions_enabled:
        return SessionToken(None, BEARER_TRANSPORT)
    return token


def cookie_session_token_of(request: Request, settings: Settings) -> str | None:
    """The token of the session cookie alone: the one a sign-in that sets a new cookie replaces."""
    token = session_token_of(request, settings)
    return token.value if token.transport == COOKIE_TRANSPORT else None


async def find_session_of(
    request: Request, session: AsyncSession, now: datetime
) -> CurrentSession | None:
    """The usable session of the request, read in the caller's transaction."""
    settings: Settings = request.app.state.settings
    token = session_token_of(request, settings)
    return await find_current_session(
        session,
        token.value,
        now,
        settings.session_lifetimes(token.transport),
        transport=token.transport,
    )


async def find_bearer_session_of(request: Request) -> CurrentSession | None:
    """The usable bearer session of the request; `None` for a cookie session too.

    It opens its own unit of work, closed before the caller's: reading a session may write its
    `last_seen_at`, a lock the caller's block should not hold while it takes others.
    """
    settings: Settings = request.app.state.settings
    token = session_token_of(request, settings)
    if token.transport != BEARER_TRANSPORT or token.value is None:
        return None
    async with unit_of_work(engine_of(request)) as session:
        return await find_session_of(request, session, utc_now())


def no_session_headers(settings: Settings) -> dict[str, str]:
    """The headers of the `401` of a route that needs a session.

    They name the scheme a client can use, once there is one: a cookie has none.
    """
    if not settings.bearer_sessions_enabled:
        return NO_STORE
    return {**NO_STORE, "WWW-Authenticate": "Bearer"}


async def require_session(request: Request) -> CurrentSession:
    """The usable session of the request, or the `401` that says there is none."""
    settings: Settings = request.app.state.settings
    async with unit_of_work(engine_of(request)) as session:
        current = await find_session_of(request, session, utc_now())
    if current is None:
        raise ProblemError(UNAUTHENTICATED, headers=no_session_headers(settings))
    return current


async def require_recent_authentication(request: Request) -> CurrentSession:
    """The session of the request, once its last proof of identity is recent enough.

    `401 unauthenticated` with no usable session, `403 reauthentication_required` when the last
    proof is older than `APP_REAUTHENTICATION_MAX_AGE_SECONDS`: the page asks for the password.
    """
    current = await require_session(request)
    settings: Settings = request.app.state.settings
    if not is_recently_authenticated(settings, current, utc_now()):
        raise ProblemError(REAUTHENTICATION_REQUIRED, headers=NO_STORE)
    return current


def is_recently_authenticated(settings: Settings, current: CurrentSession, now: datetime) -> bool:
    """Whether the session's last proof of identity is younger than the setting's maximum age.

    The maximum age is `APP_REAUTHENTICATION_MAX_AGE_SECONDS`.

    For a route that asks for a recent proof only in some cases, decided inside its unit of work:
    it takes the session from `require_session` and returns the `403` itself (ADR-0091).
    """
    max_age = timedelta(seconds=settings.reauthentication_max_age_seconds)
    return is_recent(now, current.reauthenticated_at, max_age)
