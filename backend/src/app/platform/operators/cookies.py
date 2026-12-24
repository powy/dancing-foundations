"""The three cookies of the operators' API, all with the attributes of ADR-0114, rule 4.

Each carries a token of one kind and opens that kind's addresses only: an enrollment, a sign-in
that awaits its second factor, a session. The names are apart from the public session cookie's, since
cookies ignore the port and both applications run on `localhost` in development.
"""

from fastapi import Request
from foundation_auth.sessions import SessionCookieSettings, cookie_token

from app.core.config import Settings


def enrollment_cookie(settings: Settings) -> SessionCookieSettings:
    return _cookie(settings, "operator-enrollment")


def pending_sign_in_cookie(settings: Settings) -> SessionCookieSettings:
    return _cookie(settings, "operator-sign-in")


def operator_session_cookie(settings: Settings) -> SessionCookieSettings:
    return _cookie(settings, "operator-session")


def token_in(request: Request, cookie: SessionCookieSettings) -> str | None:
    """The token a request carries in `cookie`, with a cookie split in several headers made one."""
    header = "; ".join(request.headers.getlist("cookie")) or None
    return cookie_token(header, cookie)


def _cookie(settings: Settings, name: str) -> SessionCookieSettings:
    secure = settings.session_cookie_secure
    return SessionCookieSettings(f"__Host-{name}" if secure else name, secure, same_site="Strict")
