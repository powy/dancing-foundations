"""The public code registry and the problem details body (ADR-0083, ADR-0091).

Every error the API produces has one shape: RFC 9457 problem details with a public `code`, the
parameters that code allows, the fields in error and the request's identifier. A response is
built from the allow-lists below and never from an exception, a submitted value or Pydantic's
context: a code, a controlled location and typed parameters are all that leave the process.

To add a business error, append a `ProblemCode` to `PROBLEM_CODES` with the model of its
parameters (frozen, with no field that could hold a submitted value). A router returns it with
`problem(CODE, **params)`; a dependency, which cannot return a value to the route, raises
`ProblemError(CODE, **params)` (ADR-0091, rule 4). Both end in the same body.

The functions of this module are pure, except `problem`, which reads the request's identifier.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.request_id import current_request_id

PROBLEM_MEDIA_TYPE = "application/problem+json"
# A relative reference: the foundation has no address of its own (ADR-0083). A project with a
# documentation site changes this one constant; clients compare `code`, never `type`.
PROBLEM_TYPE_BASE = "/problems/"


class ProblemParams(BaseModel):
    """The parent of every model of parameters: frozen, and refusing any unknown parameter."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class NoParams(ProblemParams):
    pass


class MinLength(ProblemParams):
    min_length: int


class MaxLength(ProblemParams):
    max_length: int


class GreaterThan(ProblemParams):
    gt: float


class GreaterOrEqual(ProblemParams):
    ge: float


class LessThan(ProblemParams):
    lt: float


class LessOrEqual(ProblemParams):
    le: float


@dataclass(frozen=True)
class ProblemCode:
    """One public code: what it is called, its HTTP status and the type of its parameters."""

    code: str
    status: int
    title: str
    params: type[ProblemParams] = NoParams

    def __post_init__(self) -> None:
        # `headers` is the keyword of `problem` and `ProblemError` for the response's headers.
        if "headers" in self.params.model_fields:
            message = f"code {self.code}: 'headers' cannot be the name of a parameter"
            raise ValueError(message)

    @property
    def type_reference(self) -> str:
        return PROBLEM_TYPE_BASE + self.code.replace("_", "-")


BAD_REQUEST = ProblemCode("bad_request", 400, "Bad request")
UNAUTHENTICATED = ProblemCode("unauthenticated", 401, "Authentication required")
FORBIDDEN = ProblemCode("forbidden", 403, "Forbidden")
NOT_FOUND = ProblemCode("not_found", 404, "Not found")
METHOD_NOT_ALLOWED = ProblemCode("method_not_allowed", 405, "Method not allowed")
CONFLICT = ProblemCode("conflict", 409, "Conflict")
PRECONDITION_FAILED = ProblemCode("precondition_failed", 412, "Precondition failed")
PAYLOAD_TOO_LARGE = ProblemCode("payload_too_large", 413, "Payload too large")
VALIDATION_FAILED = ProblemCode("validation_failed", 422, "Validation failed")
PRECONDITION_REQUIRED = ProblemCode("precondition_required", 428, "Precondition required")
TOO_MANY_REQUESTS = ProblemCode("too_many_requests", 429, "Too many requests")
INTERNAL_ERROR = ProblemCode("internal_error", 500, "Internal error")
SERVICE_UNAVAILABLE = ProblemCode("service_unavailable", 503, "Service unavailable")

# The one list of public codes. A feature appends its business errors here, never elsewhere.
PROBLEM_CODES: tuple[ProblemCode, ...] = (
    BAD_REQUEST,
    UNAUTHENTICATED,
    FORBIDDEN,
    NOT_FOUND,
    METHOD_NOT_ALLOWED,
    CONFLICT,
    PRECONDITION_FAILED,
    PAYLOAD_TOO_LARGE,
    VALIDATION_FAILED,
    PRECONDITION_REQUIRED,
    TOO_MANY_REQUESTS,
    INTERNAL_ERROR,
    SERVICE_UNAVAILABLE,
)


def code_for_status(status_code: int) -> ProblemCode:
    """The code for a status that a framework or a dependency raised with no code of its own.

    A status with no entry keeps its own number under the generic code of its class, so the
    real HTTP status always equals the body's `status` (ADR-0083).
    """
    for known in PROBLEM_CODES:
        if known.status == status_code and known.params is NoParams:
            return known
    generic = INTERNAL_ERROR if status_code >= 500 else BAD_REQUEST
    return ProblemCode(generic.code, status_code, generic.title)


# --- Fields in error --------------------------------------------------------------------------


@dataclass(frozen=True)
class FieldErrorCode:
    """A public code for one field in error, and the type of its parameters."""

    code: str
    params: type[ProblemParams] = NoParams


# Pydantic's error types, translated through this table: an update of Pydantic cannot change the
# public API, and a type that is not here becomes `invalid`, with no parameter.
FIELD_ERROR_CODES: Mapping[str, FieldErrorCode] = {
    "missing": FieldErrorCode("required"),
    "string_too_short": FieldErrorCode("string_too_short", MinLength),
    "string_too_long": FieldErrorCode("string_too_long", MaxLength),
    "too_short": FieldErrorCode("too_short", MinLength),
    "too_long": FieldErrorCode("too_long", MaxLength),
    "greater_than": FieldErrorCode("greater_than", GreaterThan),
    "greater_than_equal": FieldErrorCode("greater_than_or_equal", GreaterOrEqual),
    "less_than": FieldErrorCode("less_than", LessThan),
    "less_than_equal": FieldErrorCode("less_than_or_equal", LessOrEqual),
    "string_type": FieldErrorCode("invalid_type"),
    "int_type": FieldErrorCode("invalid_type"),
    "float_type": FieldErrorCode("invalid_type"),
    "bool_type": FieldErrorCode("invalid_type"),
    "list_type": FieldErrorCode("invalid_type"),
    "dict_type": FieldErrorCode("invalid_type"),
    "model_attributes_type": FieldErrorCode("invalid_type"),
    "int_parsing": FieldErrorCode("invalid_type"),
    "float_parsing": FieldErrorCode("invalid_type"),
    "bool_parsing": FieldErrorCode("invalid_type"),
    "int_from_float": FieldErrorCode("invalid_type"),
    "string_pattern_mismatch": FieldErrorCode("invalid_format"),
    "uuid_parsing": FieldErrorCode("invalid_format"),
    "datetime_parsing": FieldErrorCode("invalid_format"),
    "datetime_from_date_parsing": FieldErrorCode("invalid_format"),
    "date_parsing": FieldErrorCode("invalid_format"),
    "enum": FieldErrorCode("invalid_choice"),
    "literal_error": FieldErrorCode("invalid_choice"),
    "json_invalid": FieldErrorCode("invalid_json"),
    "extra_forbidden": FieldErrorCode("unknown_field"),
}
FALLBACK_FIELD_ERROR = FieldErrorCode("invalid")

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
    mapped = FIELD_ERROR_CODES.get(str(raw_error.get("type")), FALLBACK_FIELD_ERROR)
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
