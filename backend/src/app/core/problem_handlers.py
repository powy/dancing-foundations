"""Turns every error the application produces into problem details (ADR-0083).

Four handlers cover them: a `ProblemError` raised by a dependency, an HTTP error of FastAPI or
Starlette (an unknown route, a method not allowed, a flag that is off), a request that fails
validation, and any other exception, which is a failure: a generic `500` with the request's
identifier, the details going to the logs only (ADR-0091, rule 4; ADR-0050).

Converting an error keeps its headers (`WWW-Authenticate`, `Retry-After`, `Allow`, `Cache-Control`)
except `Content-Type` and `Content-Length`, which belong to the problem's body; its message and
detail are dropped.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from app.core.problem_codes import (
    FIELD_INVALID_JSON,
    INTERNAL_ERROR,
    MALFORMED_JSON,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problems import (
    BODY_LOCATION,
    FieldError,
    ProblemError,
    build_problem_response,
    code_for_status,
    field_errors,
)
from app.core.request_id import REQUEST_ID_HEADER, current_request_id

logger = logging.getLogger(__name__)

type Handler = Callable[[Request, Exception], Awaitable[Response]]

REQUEST_ID_KEY = "request_id"


def identifier_of(request: Request) -> str | None:
    """The request's identifier: the middleware keeps it in the scope, since the handler of an
    unexpected error runs outside it, after its context variable is reset."""
    state = request.scope.get("state")
    if isinstance(state, dict) and isinstance(state.get(REQUEST_ID_KEY), str):
        return str(state[REQUEST_ID_KEY])
    return current_request_id.get()


def _with_identifier(request: Request, headers: dict[str, str]) -> dict[str, str]:
    request_id = identifier_of(request)
    return headers if request_id is None else {**headers, REQUEST_ID_HEADER: request_id}


async def handle_problem_error(request: Request, exc: ProblemError) -> Response:
    return build_problem_response(
        exc.code,
        exc.params,
        request_id=identifier_of(request),
        headers=_with_identifier(request, dict(exc.headers)),
    )


async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> Response:
    # `exc.detail` is a developer's sentence, never copied; the headers are kept.
    return build_problem_response(
        code_for_status(exc.status_code),
        NoParams(),
        request_id=identifier_of(request),
        headers=_with_identifier(request, dict(exc.headers or {})),
    )


def is_malformed_json(exc: RequestValidationError) -> bool:
    """Whether the body could not be read as JSON: FastAPI's `json_invalid`, located in the body."""
    return any(
        error.get("type") == "json_invalid" and tuple(error.get("loc", ()))[:1] == BODY_LOCATION
        for error in exc.errors()
    )


async def handle_validation_error(request: Request, exc: RequestValidationError) -> Response:
    if is_malformed_json(exc):
        # The position FastAPI adds to the location is not public: the body as a whole is in error.
        return build_problem_response(
            MALFORMED_JSON,
            NoParams(),
            errors=(FieldError(location=BODY_LOCATION, code=FIELD_INVALID_JSON.code, params={}),),
            request_id=identifier_of(request),
            headers=_with_identifier(request, {}),
        )
    return build_problem_response(
        VALIDATION_FAILED,
        NoParams(),
        errors=field_errors(exc.errors()),
        request_id=identifier_of(request),
        headers=_with_identifier(request, {}),
    )


async def handle_unexpected_exception(request: Request, exc: Exception) -> Response:
    # The log keeps the type and the frames, never the message (ADR-0050). The response is the
    # same for every failure, a response that failed its own validation included.
    # The context variable was reset when the exception left the middleware: set it again so
    # the line carries the identifier the client was given.
    token = current_request_id.set(identifier_of(request))
    try:
        logger.error("unhandled exception", exc_info=exc)
    finally:
        current_request_id.reset(token)
    return build_problem_response(
        INTERNAL_ERROR,
        NoParams(),
        request_id=identifier_of(request),
        headers=_with_identifier(request, {}),
    )


def _handler[ExceptionT: Exception](
    function: Callable[[Request, ExceptionT], Awaitable[Response]],
) -> Handler:
    """The handler as the framework types it, taking any exception: it is called with its own."""

    async def handle(request: Request, exc: Exception) -> Response:
        return await function(request, cast(ExceptionT, exc))

    return handle


def install_problem_handlers(application: FastAPI) -> None:
    """Register the four handlers. The unexpected one runs in Starlette's outermost layer, so
    it answers even when a middleware fails."""
    application.add_exception_handler(ProblemError, _handler(handle_problem_error))
    application.add_exception_handler(StarletteHTTPException, _handler(handle_http_exception))
    application.add_exception_handler(RequestValidationError, _handler(handle_validation_error))
    application.add_exception_handler(Exception, handle_unexpected_exception)
