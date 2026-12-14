"""The middleware that gives each request its identifier and writes its one access line.

The identifier is the one the caller sent when its format is valid, otherwise a new one, and
it is returned in the `X-Request-ID` header (ADR-0050, C10). The access line replaces the
server's own, which writes the address received, query included: this one holds the method,
the route template, the status and the duration, never a path value or a query.
"""

import logging
import time

from opentelemetry import trace
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.request_id import (
    REQUEST_ID_HEADER,
    choose_request_id,
    current_request_id,
    generate_request_id,
)

logger = logging.getLogger("app.access")

# What the line says of a request no route took, so a scanner's address is never recorded.
UNMATCHED_ROUTE = "unmatched"


def route_template(scope: Scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else UNMATCHED_ROUTE


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = choose_request_id(
            Headers(scope=scope).get(REQUEST_ID_HEADER), generate_request_id()
        )
        token = current_request_id.set(request_id)
        # The handler of an unexpected error runs outside this middleware, after the context
        # variable is reset: the scope carries the identifier to it.
        scope.setdefault("state", {})["request_id"] = request_id
        trace.get_current_span().set_attribute("app.request_id", request_id)
        started = time.perf_counter()
        status_code = 500

        async def send_with_identifier(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self._app(scope, receive, send_with_identifier)
        finally:
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    "route": route_template(scope),
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                },
            )
            current_request_id.reset(token)
