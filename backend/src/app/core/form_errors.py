"""The fields a route refuses itself: the `422` of a rule that Pydantic's parsing does not check."""

from fastapi import Response
from foundation_auth.password_policy import (
    PasswordFault,
    PasswordTooCommon,
    PasswordTooLong,
    PasswordTooShort,
)

from app.core.problem_codes import (
    FIELD_PASSWORD_TOO_COMMON,
    FIELD_STRING_TOO_LONG,
    FIELD_STRING_TOO_SHORT,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problems import FieldError, build_problem_response
from app.core.request_id import current_request_id


def invalid_field(location: str, code: str, **params: int | float) -> FieldError:
    return FieldError(location=("body", location), code=code, params=params)


def refuse_fields(*errors: FieldError) -> Response:
    """A `422` with one entry per field in error: a business refusal, returned (ADR-0091)."""
    return build_problem_response(
        VALIDATION_FAILED, NoParams(), errors=errors, request_id=current_request_id.get()
    )


def password_error(fault: PasswordFault) -> FieldError:
    match fault:
        case PasswordTooShort(minimum=minimum):
            return invalid_field("password", FIELD_STRING_TOO_SHORT.code, min_length=minimum)
        case PasswordTooLong(maximum=maximum):
            return invalid_field("password", FIELD_STRING_TOO_LONG.code, max_length=maximum)
        case PasswordTooCommon():
            return invalid_field("password", FIELD_PASSWORD_TOO_COMMON.code)
