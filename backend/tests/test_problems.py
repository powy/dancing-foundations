"""Every error the API produces is a problem detail with a public code (ADR-0083, ADR-0091).

The routes here exist in these tests only: the application has no business route yet.
"""

import io
import json
import logging
from decimal import Decimal
from typing import Annotated, Any

import pytest
from csrf_proof import CSRF_PROOF
from fastapi import Depends, FastAPI, Header
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Environment, Settings
from app.core.logs import configure_logging
from app.core.problem_codes import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    MALFORMED_JSON,
    PROBLEM_CODES,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
)
from app.core.problem_model import ProblemCode, ProblemParams
from app.core.problem_openapi import problem_responses
from app.core.problems import (
    ProblemError,
    ProblemResponse,
    code_for_status,
    field_error,
    problem,
    public_location,
)
from app.main import create_app

PROBLEM_TYPE = "application/problem+json"
SUBMITTED_VALUE = "hunter2-the-submitted-password"


class MaxAmount(ProblemParams):
    max_amount_cents: int


REFUND_EXCEEDS_PAYMENT = ProblemCode(
    "refund_exceeds_payment", 409, "Refund exceeds payment", MaxAmount
)


class Signup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=12, max_length=64)
    age: int = Field(gt=17)


def refuse_unauthenticated() -> None:
    raise ProblemError(UNAUTHENTICATED, headers={"WWW-Authenticate": "Bearer"})


def application_with_routes() -> FastAPI:
    application = create_app(Settings(environment=Environment.TEST))

    @application.post("/api/signup", operation_id="signup", responses=problem_responses(CONFLICT))
    async def signup(body: Signup) -> dict[str, str]:
        return {"password": body.password}

    @application.post(
        "/api/refunds",
        operation_id="refund",
        responses=problem_responses(REFUND_EXCEEDS_PAYMENT, CONFLICT, FORBIDDEN),
    )
    async def refund() -> ProblemResponse:
        return problem(REFUND_EXCEEDS_PAYMENT, max_amount_cents=500)

    @application.get(
        "/api/private", operation_id="private", dependencies=[Depends(refuse_unauthenticated)]
    )
    async def private() -> dict[str, str]:
        return {}

    @application.get("/api/header", operation_id="read_header")
    async def read_header(x_token: Annotated[int, Header()]) -> dict[str, int]:
        return {"x_token": x_token}

    @application.get("/api/crash", operation_id="crash")
    async def crash() -> dict[str, str]:
        message = f"the database said {SUBMITTED_VALUE}"
        raise RuntimeError(message)

    @application.get("/api/bad-response", operation_id="bad_response", response_model=Signup)
    async def bad_response() -> dict[str, str]:
        return {"password": SUBMITTED_VALUE}

    return application


@pytest.fixture
def api() -> TestClient:
    # A failure is answered, then raised again for the server to log: the test reads the answer.
    return TestClient(application_with_routes(), raise_server_exceptions=False, headers=CSRF_PROOF)


def assert_is_problem(response: Any, code: ProblemCode) -> dict[str, Any]:
    assert response.status_code == code.status
    assert response.headers["content-type"] == PROBLEM_TYPE
    body: dict[str, Any] = response.json()
    assert set(body) == {"type", "title", "status", "code", "params", "errors", "request_id"}
    assert body["code"] == code.code
    assert body["status"] == code.status
    assert body["type"] == "/problems/" + code.code.replace("_", "-")
    assert body["request_id"] == response.headers["x-request-id"]
    return body


def test_a_returned_outcome_is_a_problem_with_its_typed_parameters(api: TestClient) -> None:
    body = assert_is_problem(api.post("/api/refunds"), REFUND_EXCEEDS_PAYMENT)

    assert body["params"] == {"max_amount_cents": 500}


def test_a_parameter_the_code_does_not_declare_is_a_bug_that_raises() -> None:
    with pytest.raises(ValueError, match="extra_forbidden|max_amount_cents"):
        problem(REFUND_EXCEEDS_PAYMENT, max_amount_cents=1, card_number="4111")
    with pytest.raises(ValueError, match="max_amount_cents"):
        problem(REFUND_EXCEEDS_PAYMENT)


def test_a_dependency_raises_and_the_headers_that_carry_meaning_survive(api: TestClient) -> None:
    response = api.get("/api/private")

    assert_is_problem(response, UNAUTHENTICATED)
    assert response.headers["www-authenticate"] == "Bearer"


def test_validation_never_sends_the_submitted_value_back(api: TestClient) -> None:
    response = api.post(
        "/api/signup",
        json={"password": SUBMITTED_VALUE[:5], "age": "old", "extra": SUBMITTED_VALUE},
    )

    body = assert_is_problem(response, VALIDATION_FAILED)
    assert SUBMITTED_VALUE[:5] not in response.text
    assert SUBMITTED_VALUE not in response.text
    assert {tuple(error["location"]): error["code"] for error in body["errors"]} == {
        ("body", "password"): "string_too_short",
        ("body", "age"): "invalid_type",
        ("body", "extra"): "unknown_field",
    }
    short = next(error for error in body["errors"] if error["code"] == "string_too_short")
    assert short["params"] == {"min_length": 12}


def test_a_header_that_fails_validation_is_located_without_its_value(api: TestClient) -> None:
    response = api.get("/api/header", headers={"x-token": SUBMITTED_VALUE})

    body = assert_is_problem(response, VALIDATION_FAILED)
    assert SUBMITTED_VALUE not in response.text
    assert body["errors"][0]["location"] == ["header", "x-token"]


def test_an_unreadable_body_is_a_malformed_json_problem(api: TestClient) -> None:
    response = api.post(
        "/api/signup", content=b'{"password": ', headers={"content-type": "application/json"}
    )

    body = assert_is_problem(response, MALFORMED_JSON)
    assert [(error["location"], error["code"]) for error in body["errors"]] == [
        (["body"], "invalid_json")
    ]


def test_a_body_that_is_not_utf_8_is_a_bad_request_problem(api: TestClient) -> None:
    response = api.post(
        "/api/signup", content=b'{"password": "\xff"}', headers={"content-type": "application/json"}
    )

    assert_is_problem(response, BAD_REQUEST)


def test_an_unknown_route_and_a_wrong_method_are_problems_that_keep_their_headers(
    api: TestClient,
) -> None:
    assert_is_problem(api.get("/api/nothing-here"), code_for_status(404))
    wrong_method = api.delete("/api/refunds")

    assert_is_problem(wrong_method, code_for_status(405))
    assert "POST" in wrong_method.headers["allow"]


def test_an_unexpected_exception_is_a_generic_500_that_hides_its_message(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="app.core.problem_handlers"):
        response = api.get("/api/crash", headers={"x-request-id": "caller-chosen-id-1"})

    body = assert_is_problem(response, code_for_status(500))
    assert body["request_id"] == "caller-chosen-id-1"
    assert SUBMITTED_VALUE not in response.text
    assert any(record.exc_info for record in caplog.records)


def test_a_response_that_fails_its_own_validation_is_an_internal_error_not_a_422(
    api: TestClient,
) -> None:
    response = api.get("/api/bad-response")

    assert_is_problem(response, code_for_status(500))
    assert SUBMITTED_VALUE not in response.text


def test_the_codes_of_the_registry_are_unique_and_their_types_never_vary() -> None:
    codes = [code.code for code in PROBLEM_CODES]
    assert len(codes) == len(set(codes))
    assert all(
        code.type_reference == "/problems/" + code.code.replace("_", "-") for code in PROBLEM_CODES
    )


def test_an_unlisted_status_keeps_its_number_under_the_generic_code_of_its_class() -> None:
    assert (code_for_status(418).code, code_for_status(418).status) == ("bad_request", 418)
    assert (code_for_status(502).code, code_for_status(502).status) == ("internal_error", 502)


@pytest.mark.parametrize(
    ("raw", "code", "params"),
    [
        (
            {"type": "string_too_long", "loc": ("body", "a"), "ctx": {"max_length": 5}},
            "string_too_long",
            {"max_length": 5},
        ),
        (
            {"type": "greater_than", "loc": ("body", "a"), "ctx": {"gt": 17}},
            "greater_than",
            {"gt": 17},
        ),
        ({"type": "missing", "loc": ("body", "a")}, "required", {}),
        # Never copied: the pattern, the message, the exception and the input.
        (
            {
                "type": "string_pattern_mismatch",
                "loc": ("body", "a"),
                "ctx": {"pattern": "^secret$"},
                "msg": SUBMITTED_VALUE,
                "input": SUBMITTED_VALUE,
            },
            "invalid_format",
            {},
        ),
        (
            {
                "type": "value_error",
                "loc": ("body",),
                "ctx": {"error": ValueError(SUBMITTED_VALUE)},
            },
            "invalid",
            {},
        ),
        ({"type": "never_heard_of_it", "loc": ()}, "invalid", {}),
        # A bound the model cannot hold falls back to the code with no parameter.
        (
            {"type": "greater_than", "loc": ("body", "a"), "ctx": {"gt": "not a number"}},
            "invalid",
            {},
        ),
    ],
)
def test_a_field_error_is_built_from_the_allow_list_only(
    raw: dict[str, Any], code: str, params: dict[str, Any]
) -> None:
    error = field_error(raw)

    assert (error.code, error.params) == (code, params)
    assert SUBMITTED_VALUE not in error.model_dump_json()


def test_a_location_hides_a_key_the_caller_chose() -> None:
    assert public_location(("body", "items", 2, "a key with spaces", "x" * 65, True)) == (
        "body",
        "items",
        2,
        "*",
        "*",
        "*",
    )


def test_the_default_422_of_the_schema_is_the_validation_problem(api: TestClient) -> None:
    schema = api.get("/openapi.json").json()
    signup = schema["paths"]["/api/signup"]["post"]["responses"]

    assert signup["422"]["content"][PROBLEM_TYPE]["schema"] == {
        "$ref": "#/components/schemas/ValidationFailedProblem"
    }
    assert "application/json" not in signup["422"]["content"]
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    assert "ValidationError" not in schema["components"]["schemas"]
    validation = schema["components"]["schemas"]["ValidationFailedProblem"]
    assert validation["properties"]["code"] == {
        "const": "validation_failed",
        "type": "string",
        "title": "Code",
    }


def test_a_route_declares_the_codes_it_can_return_with_the_schema_of_their_parameters(
    api: TestClient,
) -> None:
    schema = api.get("/openapi.json").json()
    refund = schema["paths"]["/api/refunds"]["post"]["responses"]

    assert set(refund) == {"200", "403", "409"}
    assert all(PROBLEM_TYPE in refund[status]["content"] for status in ("403", "409"))
    components = schema["components"]["schemas"]
    refund_problem = components["RefundExceedsPaymentProblem"]
    assert refund_problem["properties"]["code"]["const"] == "refund_exceeds_payment"
    assert components["MaxAmount"]["properties"]["max_amount_cents"]["type"] == "integer"
    # Two codes under one status are told apart by their `code`.
    assert (
        refund["409"]["content"][PROBLEM_TYPE]["schema"]["discriminator"]["propertyName"] == "code"
    )


def test_the_schema_of_the_application_alone_documents_its_errors_as_problems() -> None:
    schema = create_app(Settings(environment=Environment.TEST)).openapi()

    assert set(schema["paths"]) == {
        "/healthz",
        "/readyz",
        "/api/config",
        "/api/auth/sign-up",
        "/api/auth/sign-up/complete",
        "/api/auth/sign-in",
        "/api/auth/sign-in/bearer",
        "/api/auth/oidc/callback",
        "/api/auth/oidc/reauthenticate",
        "/api/auth/oidc/link",
        "/api/auth/oidc/sign-up/complete",
        "/api/auth/oidc/sign-in",
        "/api/auth/sign-out",
        "/api/auth/password-reset",
        "/api/auth/password-reset/complete",
        "/api/auth/reauthenticate",
        "/api/auth/reauthenticate/code",
        "/api/auth/reauthenticate/code/complete",
        "/api/auth/email-change",
        "/api/auth/email-change/complete",
        "/api/auth/sign-out-everywhere",
        "/api/account/settings",
        "/api/account/profile",
        "/api/account",
        "/api/account/sign-in-methods",
        "/api/account/delete",
        "/api/account/export",
        "/api/account/export/download",
        "/api/orgs",
        "/api/orgs/{organization_id}",
        "/api/orgs/{organization_id}/members/{account_id}",
        "/api/orgs/{organization_id}/leave",
        "/api/orgs/{organization_id}/delete",
        "/api/webhooks/{provider}",
        "/api/orgs/{organization_id}/activity",
        "/api/orgs/{organization_id}/members",
        "/api/orgs/{organization_id}/files",
        "/api/orgs/{organization_id}/files/{file_id}",
        "/api/orgs/{organization_id}/files/{file_id}/complete",
        "/api/orgs/{organization_id}/files/{file_id}/content",
        "/api/orgs/{organization_id}/items",
        "/api/orgs/{organization_id}/items/{item_id}",
        "/api/orgs/{organization_id}/items/{item_id}/attachments",
        "/api/orgs/{organization_id}/items/{item_id}/attachments/{attachment_id}",
        "/api/orgs/{organization_id}/items/{item_id}/attachments/{attachment_id}/content",
        "/api/orgs/{organization_id}/invitations",
        "/api/orgs/{organization_id}/invitations/{invitation_id}",
        "/api/orgs/{organization_id}/invitations/{invitation_id}/resend",
        "/api/invitations/lookup",
        "/api/invitations/accept",
    }
    # A route that reads a body documents its `422` as the problem, never FastAPI's own.
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    assert "ValidationFailedProblem" in schema["components"]["schemas"]
    # A route with nothing to validate documents no `422`.
    assert "422" not in schema["paths"]["/api/config"]["get"]["responses"]


def test_a_decimal_bound_is_not_sent_as_a_json_number() -> None:
    # Money and decimals travel as strings (ADR-0063): a bound that is a decimal is not a float.
    error = field_error(
        {"type": "greater_than", "loc": ("body", "a"), "ctx": {"gt": Decimal("0.01")}}
    )

    assert (error.code, error.params) == ("invalid", {})


def test_a_returned_problem_can_carry_headers_and_a_code_cannot_name_a_parameter_headers() -> None:
    response = problem(REFUND_EXCEEDS_PAYMENT, max_amount_cents=1, headers={"Retry-After": "30"})

    assert response.headers["retry-after"] == "30"
    with pytest.raises(ValueError, match="headers"):
        ProblemCode("odd", 409, "Odd", HeadersParam)


class HeadersParam(ProblemParams):
    headers: str


def test_a_raised_problem_keeps_its_parameters_and_its_headers_but_not_a_foreign_body_type() -> (
    None
):
    application = create_app(Settings(environment=Environment.TEST))

    @application.get("/api/limited", operation_id="limited")
    async def limited() -> None:
        raise ProblemError(
            REFUND_EXCEEDS_PAYMENT,
            headers={"Retry-After": "30", "Content-Type": "text/html"},
            max_amount_cents=7,
        )

    response = TestClient(application).get("/api/limited")

    body = assert_is_problem(response, REFUND_EXCEEDS_PAYMENT)
    assert body["params"] == {"max_amount_cents": 7}
    assert response.headers["retry-after"] == "30"


def test_the_log_line_of_an_unexpected_error_carries_the_request_identifier(
    api: TestClient,
) -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream)

    api.get("/api/crash", headers={"x-request-id": "caller-chosen-id-2"})

    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    failure = next(line for line in lines if line["message"] == "unhandled exception")
    assert failure["request_id"] == "caller-chosen-id-2"
    assert SUBMITTED_VALUE not in stream.getvalue()


def test_a_route_that_declares_two_codes_describes_both() -> None:
    application = create_app(Settings(environment=Environment.TEST))
    application.add_api_route(
        "/api/two",
        lambda: None,
        operation_id="two",
        responses=problem_responses(REFUND_EXCEEDS_PAYMENT, CONFLICT),
    )

    descriptions = application.openapi()["paths"]["/api/two"]["get"]["responses"]["409"]

    assert descriptions["description"] == "Refund exceeds payment, Conflict"


def test_the_generic_code_of_a_403_is_forbidden_not_the_csrf_refusal() -> None:
    assert code_for_status(403) is FORBIDDEN
