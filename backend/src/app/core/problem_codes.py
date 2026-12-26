"""The public codes of `contract/problem-codes.json` (ADR-0083, CTR-R8). Generated: do not edit.

Change the file, then run `mise run generate:problem-codes`; `mise run lint` fails when
this module and the file differ. A route, a service or a test names a code through the
constants below, never by writing a new `ProblemCode` of its own.
"""

from app.core.problem_model import FieldErrorCode, ProblemCode, ProblemParams


class GreaterThan(ProblemParams):
    gt: int | float


class GreaterOrEqual(ProblemParams):
    ge: int | float


class LessThan(ProblemParams):
    lt: int | float


class LessOrEqual(ProblemParams):
    le: int | float


class MaxLength(ProblemParams):
    max_length: int


class MinLength(ProblemParams):
    min_length: int


ATTACHMENT_LIMIT_REACHED = ProblemCode("attachment_limit_reached", 409, "Attachment limit reached")
BAD_REQUEST = ProblemCode("bad_request", 400, "Bad request")
CONFLICT = ProblemCode("conflict", 409, "Conflict")
CSRF_FAILED = ProblemCode("csrf_failed", 403, "Request refused")
FORBIDDEN = ProblemCode("forbidden", 403, "Forbidden")
IDEMPOTENCY_KEY_IN_PROGRESS = ProblemCode("idempotency_key_in_progress", 409, "Request in progress")
IDEMPOTENCY_KEY_REUSED = ProblemCode("idempotency_key_reused", 422, "Idempotency key reused")
INCORRECT_CODE = ProblemCode("incorrect_code", 403, "Incorrect code")
INCORRECT_PASSWORD = ProblemCode("incorrect_password", 403, "Incorrect password")
INCORRECT_SECOND_FACTOR = ProblemCode("incorrect_second_factor", 403, "Incorrect second factor")
INTERNAL_ERROR = ProblemCode("internal_error", 500, "Internal error")
INVALID_INVITATION = ProblemCode("invalid_invitation", 400, "Invalid invitation")
INVALID_LINK = ProblemCode("invalid_link", 400, "Invalid link")
MALFORMED_JSON = ProblemCode("malformed_json", 400, "Malformed JSON")
METHOD_NOT_ALLOWED = ProblemCode("method_not_allowed", 405, "Method not allowed")
NOT_FOUND = ProblemCode("not_found", 404, "Not found")
OPERATOR_SESSION_REQUIRED = ProblemCode(
    "operator_session_required",
    401,
    "Operator session required",
)
ORGANIZATION_LIMIT_REACHED = ProblemCode(
    "organization_limit_reached",
    409,
    "Organization limit reached",
)
PASSWORD_REQUIRED = ProblemCode("password_required", 403, "Password required")
PAYLOAD_TOO_LARGE = ProblemCode("payload_too_large", 413, "Payload too large")
PRECONDITION_FAILED = ProblemCode("precondition_failed", 412, "Precondition failed")
PRECONDITION_REQUIRED = ProblemCode("precondition_required", 428, "Precondition required")
REAUTHENTICATION_REQUIRED = ProblemCode("reauthentication_required", 403, "Recent sign-in required")
SERVICE_UNAVAILABLE = ProblemCode("service_unavailable", 503, "Service unavailable")
STEP_UP_REQUIRED = ProblemCode("step_up_required", 403, "Fresh proof required")
STORAGE_QUOTA_REACHED = ProblemCode("storage_quota_reached", 409, "Storage quota reached")
TOO_MANY_REQUESTS = ProblemCode("too_many_requests", 429, "Too many requests")
UNAUTHENTICATED = ProblemCode("unauthenticated", 401, "Authentication required")
UNSUPPORTED_MEDIA_TYPE = ProblemCode("unsupported_media_type", 415, "Unsupported media type")
VALIDATION_FAILED = ProblemCode("validation_failed", 422, "Validation failed")

PROBLEM_CODES: tuple[ProblemCode, ...] = (
    ATTACHMENT_LIMIT_REACHED,
    BAD_REQUEST,
    CONFLICT,
    CSRF_FAILED,
    FORBIDDEN,
    IDEMPOTENCY_KEY_IN_PROGRESS,
    IDEMPOTENCY_KEY_REUSED,
    INCORRECT_CODE,
    INCORRECT_PASSWORD,
    INCORRECT_SECOND_FACTOR,
    INTERNAL_ERROR,
    INVALID_INVITATION,
    INVALID_LINK,
    MALFORMED_JSON,
    METHOD_NOT_ALLOWED,
    NOT_FOUND,
    OPERATOR_SESSION_REQUIRED,
    ORGANIZATION_LIMIT_REACHED,
    PASSWORD_REQUIRED,
    PAYLOAD_TOO_LARGE,
    PRECONDITION_FAILED,
    PRECONDITION_REQUIRED,
    REAUTHENTICATION_REQUIRED,
    SERVICE_UNAVAILABLE,
    STEP_UP_REQUIRED,
    STORAGE_QUOTA_REACHED,
    TOO_MANY_REQUESTS,
    UNAUTHENTICATED,
    UNSUPPORTED_MEDIA_TYPE,
    VALIDATION_FAILED,
)


FIELD_GREATER_THAN = FieldErrorCode("greater_than", GreaterThan)
FIELD_GREATER_THAN_OR_EQUAL = FieldErrorCode("greater_than_or_equal", GreaterOrEqual)
FIELD_INVALID = FieldErrorCode("invalid")
FIELD_INVALID_CHOICE = FieldErrorCode("invalid_choice")
FIELD_INVALID_FORMAT = FieldErrorCode("invalid_format")
FIELD_INVALID_JSON = FieldErrorCode("invalid_json")
FIELD_INVALID_TYPE = FieldErrorCode("invalid_type")
FIELD_LESS_THAN = FieldErrorCode("less_than", LessThan)
FIELD_LESS_THAN_OR_EQUAL = FieldErrorCode("less_than_or_equal", LessOrEqual)
FIELD_PASSWORD_TOO_COMMON = FieldErrorCode("password_too_common")
FIELD_REQUIRED = FieldErrorCode("required")
FIELD_STRING_TOO_LONG = FieldErrorCode("string_too_long", MaxLength)
FIELD_STRING_TOO_SHORT = FieldErrorCode("string_too_short", MinLength)
FIELD_TOO_LONG = FieldErrorCode("too_long", MaxLength)
FIELD_TOO_SHORT = FieldErrorCode("too_short", MinLength)
FIELD_UNKNOWN_FIELD = FieldErrorCode("unknown_field")
FIELD_UNKNOWN_PARAMETER = FieldErrorCode("unknown_parameter")

FIELD_ERROR_CODES: tuple[FieldErrorCode, ...] = (
    FIELD_GREATER_THAN,
    FIELD_GREATER_THAN_OR_EQUAL,
    FIELD_INVALID,
    FIELD_INVALID_CHOICE,
    FIELD_INVALID_FORMAT,
    FIELD_INVALID_JSON,
    FIELD_INVALID_TYPE,
    FIELD_LESS_THAN,
    FIELD_LESS_THAN_OR_EQUAL,
    FIELD_PASSWORD_TOO_COMMON,
    FIELD_REQUIRED,
    FIELD_STRING_TOO_LONG,
    FIELD_STRING_TOO_SHORT,
    FIELD_TOO_LONG,
    FIELD_TOO_SHORT,
    FIELD_UNKNOWN_FIELD,
    FIELD_UNKNOWN_PARAMETER,
)
