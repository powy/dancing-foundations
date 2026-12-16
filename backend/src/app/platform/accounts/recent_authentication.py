"""The session of a request, and the dependency that asks for a recent proof of identity.

A route that makes a sensitive change (the email, the sign-in methods, a data export, the deletion
of the account: ADR-0070) declares `dependencies=[Depends(require_recent_authentication)]`, or
takes its result as an argument when it needs the account. It answers `401` with the code
`unauthenticated` when the request has no usable session and `403` with the code
`reauthentication_required` when the session's last proof of identity is older than
`APP_REAUTHENTICATION_MAX_AGE_SECONDS`. The page then asks for the password and retries.

A dependency cannot return a value to the route, so both refusals are raised (ADR-0091).
"""

from datetime import timedelta

from fastapi import Request
from foundation_auth.reauthentication import CurrentSession, find_current_session
from foundation_auth.sessions import is_recent

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.problem_codes import REAUTHENTICATION_REQUIRED, UNAUTHENTICATED
from app.core.problems import ProblemError
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.sign_in_routes import session_token_of

NO_STORE = {"Cache-Control": "no-store"}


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
    """The session of the request, once its last proof of identity is recent enough."""
    current = await require_session(request)
    settings: Settings = request.app.state.settings
    max_age = timedelta(seconds=settings.reauthentication_max_age_seconds)
    if not is_recent(utc_now(), current.reauthenticated_at, max_age):
        raise ProblemError(REAUTHENTICATION_REQUIRED, headers=NO_STORE)
    return current
