"""The session of a request, read from its cookie: the one reading every dependency shares.

It lives in `core` because both the accounts' routes and the organization context need it, and a
platform module may not import a sibling that imports it back (ADR-0003). The refusal is raised,
since a dependency cannot return a value to the route (ADR-0091).
"""

from fastapi import Request
from foundation_auth.reauthentication import CurrentSession, find_current_session
from foundation_auth.sessions import cookie_token

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.problem_codes import UNAUTHENTICATED
from app.core.problems import ProblemError
from app.core.unit_of_work import engine_of, unit_of_work

NO_STORE = {"Cache-Control": "no-store"}


def session_token_of(request: Request, settings: Settings) -> str | None:
    """The token of the session cookie, with a cookie split in several headers made one."""
    header = "; ".join(request.headers.getlist("cookie")) or None
    return cookie_token(header, settings.session_cookie())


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
