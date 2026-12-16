"""Documents the errors in the OpenAPI schema (ADR-0083, ADR-0091 rule 4).

FastAPI documents a `422` of its own and nothing else. Here the schema says what the API really
returns: every error response is `application/problem+json`, the default `422` is the problem of
`validation_failed`, and a route declares the business errors it can return with
`responses=problem_responses(CODE, …)`. Each code has its own schema, whose `code` is that code
alone and whose `params` is the model of its parameters, so the generated client types both.
"""

import copy
from functools import cache
from typing import Annotated, Any, Literal, Union, cast

from fastapi import FastAPI
from pydantic import ConfigDict, Field, create_model

from app.core.problem_codes import VALIDATION_FAILED
from app.core.problem_model import ProblemCode
from app.core.problems import PROBLEM_MEDIA_TYPE, FieldError

SCHEMA_PREFIX = "#/components/schemas/"
JSON_MEDIA_TYPE = "application/json"
FIRST_ERROR_STATUS = 400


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


def document_problems(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of the schema in which every error response is a problem.

    The default `422` of FastAPI (`HTTPValidationError`, which echoes the submitted value) is
    replaced by `validation_failed`, and an error response declared with a model of the above is
    given the media type of problem details.
    """
    documented = copy.deepcopy(schema)
    components = documented.setdefault("components", {}).setdefault("schemas", {})
    uses_default_validation = False
    for path_item in documented.get("paths", {}).values():
        for operation in path_item.values():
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
    if uses_default_validation:
        generated = problem_model(VALIDATION_FAILED).model_json_schema(
            ref_template=SCHEMA_PREFIX + "{model}"
        )
        for name, definition in generated.pop("$defs", {}).items():
            components.setdefault(name, definition)
        components.setdefault(problem_model(VALIDATION_FAILED).__name__, generated)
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
            cached = document_problems(original())
        return cached

    application.openapi = openapi  # type: ignore[method-assign]
