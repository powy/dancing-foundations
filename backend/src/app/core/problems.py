"""The public code registry and the problem details body (ADR-0083, ADR-0091).

Every error the API produces has one shape: RFC 9457 problem details with a public `code`, the
parameters that code allows, the fields in error and the request's identifier. A response is
built from the allow-lists below and never from an exception, a submitted value or Pydantic's
context: a code, a controlled location and typed parameters are all that leave the process.

The codes are generated from `contract/problem-codes.json` into `problem_codes.py`. To add a
business error, add it to that file with the schema of its parameters (no field that could hold a
submitted value) and run `mise run generate:problem-codes`. A router returns it with
`problem(CODE, **params)`; a dependency, which cannot return a value to the route, raises
`ProblemError(CODE, **params)` (ADR-0091, rule 4). Both end in the same body.

The functions of this module are pure, except `problem`, which reads the request's identifier.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.problem_codes import (
    BAD_REQUEST,
    CSRF_FAILED,
    FIELD_GREATER_THAN,
    FIELD_GREATER_THAN_OR_EQUAL,
    FIELD_INVALID,
    FIELD_INVALID_CHOICE,
    FIELD_INVALID_FORMAT,
    FIELD_INVALID_JSON,
    FIELD_INVALID_TYPE,
    FIELD_LESS_THAN,
    FIELD_LESS_THAN_OR_EQUAL,
    FIELD_REQUIRED,
    FIELD_STRING_TOO_LONG,
    FIELD_STRING_TOO_SHORT,
    FIELD_TOO_LONG,
    FIELD_TOO_SHORT,
    FIELD_UNKNOWN_FIELD,
    FIELD_UNKNOWN_PARAMETER,
    INTERNAL_ERROR,
    PROBLEM_CODES,
)
from app.core.problem_model import FieldErrorCode, NoParams, ProblemCode, ProblemParams
from app.core.request_id import current_request_id

PROBLEM_MEDIA_TYPE = "application/problem+json"
# The first segment of the location of a fault in the body (CTR-R10).
BODY_LOCATION = ("body",)


def code_for_status(status_code: int) -> ProblemCode:
    """The code for a status that a framework or a dependency raised with no code of its own.

    A status with no entry keeps its own number under the generic code of its class, so the
    real HTTP status always equals the body's `status` (ADR-0083).
    """
    for known in PROBLEM_CODES:
        # `csrf_failed` is a refusal with one cause, not the generic code of its status.
        if known.status == status_code and known.params is NoParams and known is not CSRF_FAILED:
            return known
    generic = INTERNAL_ERROR if status_code >= 500 else BAD_REQUEST
    return ProblemCode(generic.code, status_code, generic.title)


# --- Fields in error --------------------------------------------------------------------------

# Pydantic's error types, translated through this table: an update of Pydantic cannot change the
# public API, and a type that is not here becomes `invalid`, with no parameter.
PYDANTIC_FIELD_CODES: Mapping[str, FieldErrorCode] = {
    "missing": FIELD_REQUIRED,
    "string_too_short": FIELD_STRING_TOO_SHORT,
    "string_too_long": FIELD_STRING_TOO_LONG,
    "too_short": FIELD_TOO_SHORT,
    "too_long": FIELD_TOO_LONG,
    "greater_than": FIELD_GREATER_THAN,
    "greater_than_equal": FIELD_GREATER_THAN_OR_EQUAL,
    "less_than": FIELD_LESS_THAN,
    "less_than_equal": FIELD_LESS_THAN_OR_EQUAL,
    "string_type": FIELD_INVALID_TYPE,
    "int_type": FIELD_INVALID_TYPE,
    "float_type": FIELD_INVALID_TYPE,
    "bool_type": FIELD_INVALID_TYPE,
    "list_type": FIELD_INVALID_TYPE,
    "dict_type": FIELD_INVALID_TYPE,
    "model_attributes_type": FIELD_INVALID_TYPE,
    "int_parsing": FIELD_INVALID_TYPE,
    "float_parsing": FIELD_INVALID_TYPE,
    "bool_parsing": FIELD_INVALID_TYPE,
    "int_from_float": FIELD_INVALID_TYPE,
    "string_pattern_mismatch": FIELD_INVALID_FORMAT,
    "uuid_parsing": FIELD_INVALID_FORMAT,
    "datetime_parsing": FIELD_INVALID_FORMAT,
    "datetime_from_date_parsing": FIELD_INVALID_FORMAT,
    "date_parsing": FIELD_INVALID_FORMAT,
    "enum": FIELD_INVALID_CHOICE,
    "literal_error": FIELD_INVALID_CHOICE,
    "json_invalid": FIELD_INVALID_JSON,
    "extra_forbidden": FIELD_UNKNOWN_FIELD,
    # Raised by `contract_route`, not by Pydantic: a query parameter the route does not declare.
    "unknown_parameter": FIELD_UNKNOWN_PARAMETER,
}
FALLBACK_FIELD_ERROR = FIELD_INVALID

# A location segment is a field name: anything else may be a key the caller chose.
_FIELD_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
UNKNOWN_SEGMENT = "*"


class FieldError(BaseModel):
    """One field in error, as the body lists it."""

    model_config = ConfigDict(frozen=True)

    location: tuple[str | int, ...]
    code: str
    params: dict[str, int | float]


def public_location(location: Sequence[object]) -> tuple[str | int, ...]:
    """The location of an error with every segment that is not a plain field name hidden.

    A key that is not shaped like a field name (spaces, too long) is shown as `*`. A key shaped
    like one is kept: it cannot be told from a field name, so a mapping key is never a secret.
    """
    return tuple(
        segment
        if isinstance(segment, int) and not isinstance(segment, bool)
        else segment
        if isinstance(segment, str) and _FIELD_NAME.fullmatch(segment)
        else UNKNOWN_SEGMENT
        for segment in location
    )


def field_error(raw_error: Mapping[str, Any]) -> FieldError:
    """The public form of one Pydantic error: its mapped code, its location, allowed parameters.

    Only the context keys the code's parameter model names are read, so an error message, an
    exception or a submitted value in the context never reaches the body.
    """
    mapped = PYDANTIC_FIELD_CODES.get(str(raw_error.get("type")), FALLBACK_FIELD_ERROR)
    context = raw_error.get("ctx")
    context = context if isinstance(context, Mapping) else {}
    # Plain numbers only: a decimal bound would become a float, and money travels as a string.
    allowed = {
        key: context[key]
        for key in mapped.params.model_fields
        if type(context.get(key)) in {int, float}
    }
    try:
        params = mapped.params.model_validate(allowed)
    except ValidationError:
        # A context the model cannot hold as is (a decimal bound is not turned into a float): the code with no parameter.
        mapped, params = FALLBACK_FIELD_ERROR, NoParams()
    location = raw_error.get("loc")
    return FieldError(
        location=public_location(location if isinstance(location, Sequence) else ()),
        code=mapped.code,
        params=params.model_dump(),
    )


def field_errors(raw_errors: Sequence[Mapping[str, Any]]) -> tuple[FieldError, ...]:
    return tuple(field_error(raw_error) for raw_error in raw_errors)


# --- The body ---------------------------------------------------------------------------------


def problem_body(
    code: ProblemCode,
    params: ProblemParams,
    errors: Sequence[FieldError],
    request_id: str | None,
) -> dict[str, Any]:
    """The JSON body of a problem: the shape of ADR-0083, built from typed parts only."""
    return {
        "type": code.type_reference,
        "title": code.title,
        "status": code.status,
        "code": code.code,
        "params": params.model_dump(mode="json"),
        "errors": [error.model_dump(mode="json") for error in errors],
        "request_id": request_id,
    }


class ProblemResponse(JSONResponse):
    media_type = PROBLEM_MEDIA_TYPE


def build_problem_response(
    code: ProblemCode,
    params: ProblemParams,
    *,
    errors: Sequence[FieldError] = (),
    request_id: str | None,
    headers: Mapping[str, str] | None = None,
) -> ProblemResponse:
    return ProblemResponse(
        content=problem_body(code, params, errors, request_id),
        status_code=code.status,
        # The body and its type are the problem's own: an exception's cannot replace them.
        headers={
            name: value
            for name, value in (headers or {}).items()
            if name.lower() not in {"content-type", "content-length"}
        },
    )


def problem(
    code: ProblemCode, *, headers: Mapping[str, str] | None = None, **params: object
) -> ProblemResponse:
    """The response of a business outcome a router handled: `return problem(CODE, key=value)`.

    The parameters are checked against the code's model, so a missing or extra one is a bug that
    raises. The request's identifier is the one of the request being handled.
    """
    return build_problem_response(
        code,
        code.params.model_validate(params),
        request_id=current_request_id.get(),
        headers=headers,
    )


class ProblemError(Exception):
    """A failure a route dependency raises, since it cannot return a value to the route.

    The application's handler answers it with the same body as `problem` (ADR-0091, rule 4).
    `headers` carry what the status means, such as `WWW-Authenticate` or `Retry-After`.
    """

    def __init__(
        self, code: ProblemCode, *, headers: Mapping[str, str] | None = None, **params: object
    ) -> None:
        super().__init__(code.code)
        self.code = code
        self.params = code.params.model_validate(params)
        self.headers: Mapping[str, str] = headers or {}
