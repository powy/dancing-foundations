"""The session of a request, read from its cookie: the one reading every dependency shares.

It lives in `core` because both the accounts' routes and the organizations' need it, and a
platform module may not import a sibling that imports it back (ADR-0003). It also holds the
dependency that asks for a recent proof of identity (ADR-0070), for the same reason. The refusals
are raised, since a dependency cannot return a value to the route (ADR-0091).
"""

from datetime import datetime, timedelta

from fastapi import Request
from foundation_auth.reauthentication import CurrentSession, find_current_session
from foundation_auth.sessions import SessionCookieSettings, cookie_token, is_recent

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.problem_codes import REAUTHENTICATION_REQUIRED, UNAUTHENTICATED
from app.core.problems import ProblemError
from app.core.unit_of_work import engine_of, unit_of_work

NO_STORE = {"Cache-Control": "no-store"}


def token_in(request: Request, cookie: SessionCookieSettings) -> str | None:
    """The token a request carries in `cookie`, with a cookie split in several headers made one."""
    header = "; ".join(request.headers.getlist("cookie")) or None
    return cookie_token(header, cookie)


def session_token_of(request: Request, settings: Settings) -> str | None:
    """The token of the session cookie."""
    return token_in(request, settings.session_cookie())


async def require_session(request: Request) -> CurrentSession:
    """The usable session of the request, or the `401` that says there is none."""
    settings: Settings = request.app.state.settings
    async with unit_of_work(engine_of(request)) as session:
        current = await find_current_session(
            session, session_token_of(request, settings), utc_now(), settings.session_lifetimes()
        )
    if current is None:
        raise ProblemError(UNAUTHENTICATED, headers=NO_STORE)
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
