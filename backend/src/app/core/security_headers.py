"""The security headers every response carries (C10).

The frontend and the API share one origin (ADR-0018), so the policy opens nothing to another
one: scripts, styles, images, fonts and requests come from this origin only, the page cannot be
framed, and a form posts here only. The built frontend has no inline script or style; a page
that needs one changes this policy in the open, not by accident.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
)

# The interactive documentation pages that FastAPI serves outside production load their
# scripts and styles from a public CDN and start with an inline script: they get the policy
# they need, and only on their own addresses.
DOCUMENTATION_CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net",
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net",
        "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.redoc.ly",
        "font-src 'self' data: https://fonts.gstatic.com",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'none'",
    )
)

# Two years, as browsers' preload lists ask; a browser ignores it on a plain HTTP address.
STRICT_TRANSPORT_SECURITY = "max-age=63072000; includeSubDomains"

FIXED_HEADERS = (
    ("Strict-Transport-Security", STRICT_TRANSPORT_SECURITY),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
)


def security_headers(path: str, documentation_paths: frozenset[str]) -> tuple[tuple[str, str], ...]:
    """The headers of the response to `path`."""
    policy = (
        DOCUMENTATION_CONTENT_SECURITY_POLICY
        if path in documentation_paths
        else CONTENT_SECURITY_POLICY
    )
    return (*FIXED_HEADERS, ("Content-Security-Policy", policy))


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, documentation_paths: frozenset[str] = frozenset()) -> None:
        self._app = app
        self._documentation_paths = documentation_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = security_headers(scope["path"], self._documentation_paths)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                for name, value in headers:
                    response_headers[name] = value
            await send(message)

        await self._app(scope, receive, send_with_headers)
