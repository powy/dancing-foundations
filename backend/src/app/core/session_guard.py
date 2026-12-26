"""The checks every request under `/api` passes before routing: one transport, and CSRF (ADR-0018).

Two refusals, both before the router runs, so a request that is refused reaches no route, no
dependency and no database:

- a request that carries the session cookie and an `Authorization` header is refused, so a bogus
  bearer header cannot switch the CSRF check off; and
- a request that can change state must come from the application's own origin and carry the
  custom header (`foundation_auth.csrf`). Sign-in, sign-out and a request with a bearer token are
  no exception. A request with neither an `Origin` nor a cookie, which no page sends, needs the
  custom header alone (ADR-0107).

The decisions are the authentication package's; this module reads the request and answers.
"""

import logging
from collections.abc import Sequence

from foundation_auth.csrf import CSRF_HEADER, CsrfRefused, check_csrf, request_origin
from foundation_auth.sessions import (
    BearerAndCookie,
    Credentials,
    SessionCookieSettings,
    resolve_credentials,
)
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.problem_codes import BAD_REQUEST, CSRF_FAILED
from app.core.problem_model import NoParams, ProblemCode
from app.core.problems import build_problem_response
from app.core.request_id import current_request_id

logger = logging.getLogger(__name__)

# The signed addresses of the local storage (ADR-0058): a direct upload carries only what the
# protocol tells it to, and its signature is its proof, so no session or CSRF proof is asked.
SIGNED_STORAGE_PREFIX = "/api/storage/"

# What a provider sends (ADR-0066): there is no browser and no session, and the signature of the
# raw body is the proof, checked by the route before it reads anything.
WEBHOOK_PREFIX = "/api/webhooks/"

API_PREFIX = "/api"


def is_api_path(path: str, root_path: str = "") -> bool:
    """Whether the guard applies: the path as routing reads it, with the root path and repeated
    leading slashes removed (the frontend's router treats `//api/x` as an API address too)."""
    routed = path.removeprefix(root_path) if root_path else path
    normalized = "/" + routed.lstrip("/")
    return normalized == API_PREFIX or normalized.startswith(f"{API_PREFIX}/")


def credentials_of(headers: Headers, cookie: SessionCookieSettings) -> Credentials:
    """The credentials of a request, a header sent several times made one.

    HTTP/2 may split the cookie: its parts are joined by `; `. Several `Authorization` headers are
    ambiguous: joined, they make a value no token has the form of, so none of them is chosen.
    """
    separators = {"cookie": "; ", "authorization": ", "}
    joined = {
        name: separator.join(headers.getlist(name))
        for name, separator in separators.items()
        if name in headers
    }
    return resolve_credentials(joined, cookie)


def refusal_of(
    method: str, scheme: str, headers: Headers, cookies: Sequence[SessionCookieSettings]
) -> tuple[ProblemCode, str] | None:
    """The code and the reason (for the logs only) of a request to refuse, or `None`."""
    if any(credentials_of(headers, cookie) == BearerAndCookie() for cookie in cookies):
        return BAD_REQUEST, "a session cookie and an Authorization header"
    proof = {name: headers[name] for name in ("origin", CSRF_HEADER) if name in headers}
    own_origin = request_origin(scheme, headers.get("host"))
    decision = check_csrf(method, proof, own_origin, carries_cookie="cookie" in headers)
    return (CSRF_FAILED, decision.reason) if isinstance(decision, CsrfRefused) else None


class SessionGuardMiddleware:
    def __init__(self, app: ASGIApp, cookies: Sequence[SessionCookieSettings]) -> None:
        self._app = app
        # Every cookie of the application that is a credential: the public one has one.
        self._cookies = tuple(cookies)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not is_api_path(scope["path"], scope.get("root_path", ""))
            or scope["path"].startswith((SIGNED_STORAGE_PREFIX, WEBHOOK_PREFIX))
        ):
            await self._app(scope, receive, send)
            return
        refusal = refusal_of(scope["method"], scope["scheme"], Headers(scope=scope), self._cookies)
        if refusal is None:
            await self._app(scope, receive, send)
            return
        code, reason = refusal
        logger.warning("request refused: %s", reason, extra={"code": code.code})
        response = build_problem_response(code, NoParams(), request_id=current_request_id.get())
        await response(scope, receive, send)
