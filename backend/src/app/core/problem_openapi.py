"""Documents the errors in the OpenAPI schema (ADR-0083, ADR-0091 rule 4).

FastAPI documents a `422` of its own and nothing else. Here the schema says what the API really
returns: every error response is `application/problem+json`, the default `422` is the problem of
`validation_failed`, and a route declares the business errors it can return with
`responses=problem_responses(CODE, …)`. Each code has its own schema, whose `code` is that code
alone and whose `params` is the model of its parameters, so the generated client types both.

A route that reads a JSON body has nothing to declare for a body that cannot be read: the refusals
of `UNREADABLE_BODY_CODES` are added here to every such route, beside a `400` of its own.
"""

import copy
from collections.abc import Collection, Sequence
from functools import cache
from typing import Annotated, Any, Literal, Union, cast

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from pydantic import ConfigDict, Field, create_model
from starlette.routing import BaseRoute

from app.core.contract_route import JSON_MEDIA_TYPE, reads_json_body
from app.core.problem_codes import BAD_REQUEST, MALFORMED_JSON, VALIDATION_FAILED
from app.core.problem_model import ProblemCode
from app.core.problems import PROBLEM_MEDIA_TYPE, FieldError

SCHEMA_PREFIX = "#/components/schemas/"
FIRST_ERROR_STATUS = 400
# The answers to a JSON body that cannot be decoded: `malformed_json` when the text is not JSON,
# `bad_request` when the bytes are not UTF-8 text.
UNREADABLE_BODY_CODES = (MALFORMED_JSON, BAD_REQUEST)
UNREADABLE_BODY_STATUS = "400"


@cache
def problem_model(code: ProblemCode) -> type[Any]:
    """The schema of one code's response: its code, status and type are constants."""
    literal = cast(Any, Literal)
    name = "".join(word.capitalize() for word in code.code.split("_")) + "Problem"
    return create_model(
        name,
        __config__=ConfigDict(frozen=True),
        type=(literal[code.type_reference], ...),
        title=(str, ...),
        status=(literal[code.status], ...),
        code=(literal[code.code], ...),
        params=(code.params, ...),
        errors=(tuple[FieldError, ...], ...),
        request_id=(str | None, ...),
    )


def problem_responses(*codes: ProblemCode) -> dict[int | str, dict[str, Any]]:
    """The `responses` of a route: one entry per status, listing the codes it can return there."""
    codes_by_status: dict[int, list[ProblemCode]] = {}
    for code in codes:
        codes_by_status.setdefault(code.status, []).append(code)
    return {
        status: {
            "model": (
                problem_model(group[0])
                if len(group) == 1
                else Annotated[
                    Union[*(problem_model(code) for code in group)],  # noqa: UP007
                    Field(discriminator="code"),
                ]
            ),
            "description": ", ".join(code.title for code in group),
        }
        for status, group in sorted(codes_by_status.items())
    }


def _is_default_validation_error(response: dict[str, Any]) -> bool:
    schema = response.get("content", {}).get(JSON_MEDIA_TYPE, {}).get("schema", {})
    return str(schema.get("$ref", "")).endswith("/HTTPValidationError")


def _as_problem_media_type(response: dict[str, Any]) -> None:
    content = response.get("content", {})
    if JSON_MEDIA_TYPE in content:
        content[PROBLEM_MEDIA_TYPE] = content.pop(JSON_MEDIA_TYPE)


def json_body_operations(routes: Sequence[BaseRoute]) -> frozenset[tuple[str, str]]:
    """The path and the method of the operations whose body FastAPI decodes as JSON. The document
    alone cannot tell: a route that reads the raw bytes itself documents a JSON body too."""
    return frozenset(
        (context.path_format, method.lower())
        for context in iter_route_contexts(routes)
        if context.path_format is not None and reads_json_body(getattr(context, "body_field", None))
        for method in context.methods or ()
    )


def _add_component(components: dict[str, Any], code: ProblemCode) -> str:
    """Put the schema of a code's problem in the components, and return the reference to it."""
    model = problem_model(code)
    generated = model.model_json_schema(ref_template=SCHEMA_PREFIX + "{model}")
    for name, definition in generated.pop("$defs", {}).items():
        components.setdefault(name, definition)
    components.setdefault(model.__name__, generated)
    return SCHEMA_PREFIX + model.__name__


def _declare_unreadable_body(responses: dict[str, Any], components: dict[str, Any]) -> None:
    """Add the refusals of a body that cannot be decoded to the `400` of a route, or make one."""
    references: list[str] = []
    descriptions: list[str] = []
    declared = responses.get(UNREADABLE_BODY_STATUS)
    if declared is not None:
        schema = declared["content"][PROBLEM_MEDIA_TYPE]["schema"]
        references += [option["$ref"] for option in schema.get("oneOf", [schema])]
        descriptions.append(declared["description"])
    for code in UNREADABLE_BODY_CODES:
        reference = _add_component(components, code)
        if reference not in references:
            references.append(reference)
            descriptions.append(code.title)
    mapping = {
        components[reference.removeprefix(SCHEMA_PREFIX)]["properties"]["code"]["const"]: reference
        for reference in references
    }
    union = {
        "oneOf": [{"$ref": reference} for reference in references],
        "discriminator": {"propertyName": "code", "mapping": mapping},
    }
    responses[UNREADABLE_BODY_STATUS] = {
        "description": ", ".join(descriptions),
        "content": {PROBLEM_MEDIA_TYPE: {"schema": union}},
    }


def document_problems(
    schema: dict[str, Any], json_operations: Collection[tuple[str, str]]
) -> dict[str, Any]:
    """A copy of the schema in which every error response is a problem.

    The default `422` of FastAPI (`HTTPValidationError`, which echoes the submitted value) is
    replaced by `validation_failed`, and an error response declared with a model of the above is
    given the media type of problem details. The `json_operations` also declare the refusals of a
    body that cannot be decoded.
    """
    documented = copy.deepcopy(schema)
    components = documented.setdefault("components", {}).setdefault("schemas", {})
    uses_default_validation = False
    for path, path_item in documented.get("paths", {}).items():
        for method, operation in path_item.items():
            responses = operation.get("responses", {}) if isinstance(operation, dict) else {}
            for status, response in responses.items():
                if not (status.isdigit() and int(status) >= FIRST_ERROR_STATUS):
                    continue
                if _is_default_validation_error(response):
                    uses_default_validation = True
                    reference = SCHEMA_PREFIX + problem_model(VALIDATION_FAILED).__name__
                    response["content"][JSON_MEDIA_TYPE]["schema"] = {"$ref": reference}
                    response["description"] = VALIDATION_FAILED.title
                _as_problem_media_type(response)
            if (path, method) in json_operations:
                _declare_unreadable_body(responses, components)
    if uses_default_validation:
        _add_component(components, VALIDATION_FAILED)
    for default_name in ("HTTPValidationError", "ValidationError"):
        components.pop(default_name, None)
    return documented


def install_problem_openapi(application: FastAPI) -> None:
    """Make `application.openapi()` return the documented schema, built once."""
    original = application.openapi
    cached: dict[str, Any] | None = None

    def openapi() -> dict[str, Any]:
        nonlocal cached
        if cached is None:
            cached = document_problems(original(), json_body_operations(application.routes))
        return cached

    application.openapi = openapi  # type: ignore[method-assign]
