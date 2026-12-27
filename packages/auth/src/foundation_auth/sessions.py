"""The session contract of ADR-0018, as decisions: the cookie, the lifetimes and the transport.

Nothing here reads the environment, the clock or the database: the application passes in its
settings and the instant, and stores what these functions decide (ADR-0072).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Literal

COOKIE_NAME_FORMAT: Final = re.compile(r"[A-Za-z0-9_-]+")

# The production cookie: a `__Host-` cookie must be `Secure`, have `Path=/` and no `Domain`.
PRODUCTION_COOKIE_NAME: Final = "__Host-session"
# Development and tests run over plain HTTP, where WebKit refuses a `Secure` cookie (ADR-0018).
DEVELOPMENT_COOKIE_NAME: Final = "session"

# A cookie session: 90 days absolute, 14 days idle (ADR-0018).
DEFAULT_ABSOLUTE_LIFETIME_SECONDS: Final = 90 * 24 * 3600
DEFAULT_IDLE_LIFETIME_SECONDS: Final = 14 * 24 * 3600
# A bearer session: one year absolute, 90 days idle, so a phone used once a month stays signed
# in (ADR-0107).
DEFAULT_BEARER_ABSOLUTE_LIFETIME_SECONDS: Final = 365 * 24 * 3600
DEFAULT_BEARER_IDLE_LIFETIME_SECONDS: Final = 90 * 24 * 3600
# A sensitive change needs a sign-in or a re-authentication less than 10 minutes old (ADR-0070).
DEFAULT_REAUTHENTICATION_MAX_AGE_SECONDS: Final = 10 * 60
# `last_seen_at` is written at most this often, so a busy session is not an update per request.
LAST_SEEN_INTERVAL: Final = timedelta(minutes=5)


@dataclass(frozen=True)
class SessionCookieSettings:
    name: str
    secure: bool
    # An operator's cookie is `Strict`: no link from another site opens a backoffice page (ADR-0114).
    same_site: Literal["Lax", "Strict"] = "Lax"

    def __post_init__(self) -> None:
        if not COOKIE_NAME_FORMAT.fullmatch(self.name):
            message = "the session cookie's name must be made of letters, digits, - and _"
            raise ValueError(message)
        if self.name.startswith("__Host-") and not self.secure:
            message = "a cookie named with the __Host- prefix must be Secure"
            raise ValueError(message)


def is_production_cookie(settings: SessionCookieSettings) -> bool:
    """Production starts only with `__Host-session`, `Secure` (ADR-0018)."""
    return settings.name == PRODUCTION_COOKIE_NAME and settings.secure


def set_cookie_header(settings: SessionCookieSettings, token: str, max_age_seconds: int) -> str:
    """The `Set-Cookie` value that stores the session: HttpOnly, `Path=/`, no `Domain`."""
    attributes = [f"{settings.name}={token}", f"Max-Age={max_age_seconds}", "Path=/", "HttpOnly"]
    if settings.secure:
        attributes.append("Secure")
    attributes.append(f"SameSite={settings.same_site}")
    return "; ".join(attributes)


def clear_cookie_header(settings: SessionCookieSettings) -> str:
    """The `Set-Cookie` value that removes the cookie: same name and attributes, already expired."""
    return set_cookie_header(settings, "", 0)


def cookie_token(cookie_header: str | None, settings: SessionCookieSettings) -> str | None:
    """The session cookie's value in a `Cookie` header; a repeated cookie counts as none.

    Two cookies of that name are ambiguous: refusing both is safer than guessing which one a
    browser meant.
    """
    if cookie_header is None:
        return None
    values = [
        value
        for name, _, value in (piece.strip().partition("=") for piece in cookie_header.split(";"))
        if name == settings.name
    ]
    return values[0] if len(values) == 1 else None


@dataclass(frozen=True)
class SessionLifetimes:
    absolute: timedelta
    idle: timedelta

    def __post_init__(self) -> None:
        if self.absolute <= timedelta(0) or self.idle <= timedelta(0):
            message = "a session's lifetimes must be positive"
            raise ValueError(message)

    def expires_at(self, created_at: datetime) -> datetime:
        return created_at + self.absolute


@dataclass(frozen=True)
class SessionActive:
    """The session may be used; `touch` says whether `last_seen_at` is due for an update."""

    touch: bool


@dataclass(frozen=True)
class SessionExpired:
    """Past its absolute or its idle expiry: the same refusal for both, nothing says which."""


SessionState = SessionActive | SessionExpired


def session_state(
    lifetimes: SessionLifetimes,
    *,
    now: datetime,
    expires_at: datetime,
    last_seen_at: datetime,
    last_seen_interval: timedelta = LAST_SEEN_INTERVAL,
) -> SessionState:
    """Whether a session is still valid at `now`, enforced by the server (ADR-0018).

    `last_seen_interval` is how late `last_seen_at` may be written: an idle lifetime of minutes
    needs less than the default.
    """
    if now >= expires_at or now >= last_seen_at + lifetimes.idle:
        return SessionExpired()
    return SessionActive(touch=now - last_seen_at >= last_seen_interval)


def is_recent(now: datetime, reauthenticated_at: datetime | None, max_age: timedelta) -> bool:
    """Whether the session's last proof of identity is less than `max_age` old, and not in the
    future (ADR-0070): a session that records none is not recent."""
    if reauthenticated_at is None:
        return False
    return timedelta(0) <= now - reauthenticated_at < max_age


# How a session's token travels, as `sessions.transport` stores it. A token stands for a session
# only on the transport the session was opened for (ADR-0107).
Transport = Literal["cookie", "bearer"]
COOKIE_TRANSPORT: Final = "cookie"
BEARER_TRANSPORT: Final = "bearer"


@dataclass(frozen=True)
class CookieSession:
    """The request carries a session cookie (possibly absent: no token)."""

    token: str | None = field(repr=False)


@dataclass(frozen=True)
class BearerAndCookie:
    """Both transports at once: refused, so a bogus bearer header cannot skip the CSRF check."""


@dataclass(frozen=True)
class BearerCredentials:
    """The request carries an `Authorization` header alone (no token when it holds none)."""

    token: str | None = field(repr=False)


Credentials = CookieSession | BearerAndCookie | BearerCredentials


def resolve_credentials(headers: Mapping[str, str], settings: SessionCookieSettings) -> Credentials:
    """Which credentials a request carries. Header names are matched in lower case."""
    authorization = headers.get("authorization")
    cookie_header = headers.get("cookie")
    if authorization is None:
        return CookieSession(cookie_token(cookie_header, settings))
    if _names_cookie(cookie_header, settings):
        return BearerAndCookie()
    return BearerCredentials(_bearer_token(authorization))


def _bearer_token(authorization: str) -> str | None:
    """The token of an `Authorization` value, `None` for another scheme or an empty token."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def _names_cookie(cookie_header: str | None, settings: SessionCookieSettings) -> bool:
    return cookie_header is not None and any(
        piece.strip().partition("=")[0] == settings.name for piece in cookie_header.split(";")
    )


# The account's `last_active_at` is written by the use of a session at most this often (C08).
ACTIVITY_INTERVAL: Final = timedelta(days=1)


def activity_is_due(now: datetime, last_active_at: datetime | None) -> bool:
    """Whether the use of a session should write the account's activity again (never written: yes)."""
    return last_active_at is None or now - last_active_at >= ACTIVITY_INTERVAL
