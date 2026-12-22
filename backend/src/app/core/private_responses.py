"""`Cache-Control: private, no-store` on every answer about an organization (ADR-0054).

A shared proxy must never serve an organization's data to someone else. The header is set here,
once, on every response to an address under `/api/orgs`, whatever produced it: a route, a refusal
of the dependency or a validation error (an unexpected failure is answered outside the
middleware and does not get it). A route that forgot to add it, or a
route added later, is covered. A header a route already set is replaced.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

PRIVATE_NO_STORE = "private, no-store"
ORGANIZATION_PREFIX = "/api/orgs"


def is_organization_path(path: str) -> bool:
    """Whether `path` is `/api/orgs` itself or an address below it."""
    return path == ORGANIZATION_PREFIX or path.startswith(ORGANIZATION_PREFIX + "/")


class PrivateResponsesMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_organization_path(scope["path"]):
            await self._app(scope, receive, send)
            return

        async def send_private(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = PRIVATE_NO_STORE
            await send(message)

        await self._app(scope, receive, send_private)
