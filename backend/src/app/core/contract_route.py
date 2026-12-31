"""The two refusals FastAPI does not make on its own: a body that is not JSON and an unknown query
parameter (CTR-R9, CTR-R10).

FastAPI reads a body sent under any media type as if it were JSON, and ignores a query parameter
no route declares. The contract refuses both, before the route runs: `415` with the code
`unsupported_media_type` when a route that reads a JSON body gets another media type, and `422`
with the field code `unknown_parameter`, located at `["query", <name>]`, for each query parameter
the route does not declare. Every router of the application is made with `api_router()`, and a
test refuses a route that is not a `ContractRoute`.

The functions that decide are pure; the route class only reads the request and raises.
"""

from collections.abc import Callable, Collection, Coroutine, Iterable
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.dependencies.models import Dependant
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel

from app.core.problem_codes import UNSUPPORTED_MEDIA_TYPE
from app.core.problems import ProblemError

JSON_MEDIA_TYPE = "application/json"
QUERY_LOCATION = "query"


def is_json_media_type(content_type: str) -> bool:
    """Whether a `Content-Type` header names JSON: `application/json` or any `+json` type."""
    media_type = content_type.split(";", 1)[0].strip().lower()
    return media_type == JSON_MEDIA_TYPE or (
        media_type.startswith("application/") and media_type.endswith("+json")
    )


def refuses_media_type(expects_json: bool, content_type: str | None) -> bool:
    """A route that reads JSON refuses a body that says it is something else.

    A request with no `Content-Type` is read as JSON, as FastAPI does: only a body that names
    another type is refused.
    """
    return expects_json and content_type is not None and not is_json_media_type(content_type)


def unknown_parameters(received: Iterable[str], declared: Collection[str]) -> tuple[str, ...]:
    """The query parameters received that the route does not declare, in the order received."""
    return tuple(dict.fromkeys(name for name in received if name not in declared))


def declared_query_names(dependant: Dependant) -> frozenset[str]:
    """Every query parameter a route reads: its own, its dependencies' and a query model's fields."""
    names: set[str] = set()
    pending = [dependant]
    while pending:
        current = pending.pop()
        pending.extend(current.dependencies)
        for field in current.query_params:
            model = field.field_info.annotation
            if isinstance(model, type) and issubclass(model, BaseModel):
                names.update(info.alias or name for name, info in model.model_fields.items())
            else:
                names.add(field.alias)
    return frozenset(names)


def reads_json_body(body_field: object) -> bool:
    """Whether a route's `body_field` (`None` without a body) is one FastAPI decodes as JSON."""
    field_info = getattr(body_field, "field_info", None)
    media_type = getattr(field_info, "media_type", None)
    return isinstance(media_type, str) and is_json_media_type(media_type)


class ContractRoute(APIRoute):
    """An API route that also makes the two refusals of the contract."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()
        declared = declared_query_names(self.dependant)
        expects_json = reads_json_body(self.body_field)

        async def contract_handler(request: Request) -> Response:
            unknown = unknown_parameters(request.query_params.keys(), declared)
            if unknown:
                raise RequestValidationError(
                    [
                        {"type": "unknown_parameter", "loc": (QUERY_LOCATION, name)}
                        for name in unknown
                    ]
                )
            has_body = request.headers.get("content-length", "0") != "0" or (
                "transfer-encoding" in request.headers
            )
            if has_body and refuses_media_type(expects_json, request.headers.get("content-type")):
                raise ProblemError(UNSUPPORTED_MEDIA_TYPE)
            return await handle(request)

        return contract_handler


def api_router(**options: Any) -> APIRouter:
    """A router whose routes make the refusals of the contract."""
    return APIRouter(route_class=ContractRoute, **options)
