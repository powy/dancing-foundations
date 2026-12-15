"""The code registry is `contract/problem-codes.json`, and the validation rules are kept (CTR-R8 to R10).

The file is the source: the module of constants is generated from it, and these tests keep the rest
of the code honest against it, in both directions.
"""

import ast
import json
import re
from pathlib import Path
from typing import Annotated, Any

import pytest
from csrf_proof import CSRF_PROOF
from fastapi import FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Environment, Settings
from app.core.contract_route import (
    is_json_media_type,
    refuses_media_type,
    unknown_parameters,
)
from app.core.problem_codes import FIELD_ERROR_CODES, PROBLEM_CODES
from app.core.problem_model import FieldErrorCode
from app.core.problems import PYDANTIC_FIELD_CODES
from app.main import create_app

ROOT = Path(__file__).parents[2]
REGISTRY = json.loads((ROOT / "contract" / "problem-codes.json").read_text(encoding="utf-8"))
DOCUMENT = json.loads((ROOT / "contract" / "openapi.json").read_text(encoding="utf-8"))
SOURCE = ROOT / "backend" / "src" / "app"
PROBLEM_TYPE = "application/problem+json"
# The codes the framework answers whatever the route declares: an unknown route, a wrong method,
# a failure, and the refusals of a request that fails validation or is not JSON.
ANSWERED_BY_THE_FRAMEWORK = frozenset(
    {
        "bad_request",
        # The CSRF check answers it before routing, for any unsafe request (ADR-0018).
        "csrf_failed",
        "internal_error",
        "malformed_json",
        "method_not_allowed",
        "not_found",
        "unsupported_media_type",
        "validation_failed",
    }
)
# The codes of ADR-0083 that no route declares yet, because the application has no route that
# can return them. A route that declares one removes it from this list, and the test below fails
# until it does: the list can only shrink.
AWAITING_THE_FIRST_ROUTE = frozenset(
    {
        "forbidden",
        "payload_too_large",
        "precondition_failed",
        "precondition_required",
        # Only a dependency raises it, and no sensitive route declares the dependency yet.
        "reauthentication_required",
        "too_many_requests",
    }
)


def declared_codes(document: dict[str, Any]) -> set[str]:
    """The codes the schemas of a document name: each problem's `code` is a constant."""
    schemas = document.get("components", {}).get("schemas", {})
    return {
        schema["properties"]["code"]["const"]
        for schema in schemas.values()
        if "const" in schema.get("properties", {}).get("code", {})
    }


@pytest.mark.req("CTR-R8")
def test_the_constants_are_the_codes_of_the_file() -> None:
    assert {
        code.code: (code.status, code.title, code.type_reference, set(code.params.model_fields))
        for code in PROBLEM_CODES
    } == {
        name: (
            entry["status"],
            entry["title"],
            entry["type"],
            set(entry["params"]["properties"]),
        )
        for name, entry in REGISTRY["codes"].items()
    }
    assert {code.code: set(code.params.model_fields) for code in FIELD_ERROR_CODES} == {
        name: set(entry["params"]["properties"]) for name, entry in REGISTRY["field_codes"].items()
    }


@pytest.mark.req("CTR-R8")
def test_the_list_is_closed_the_code_of_a_framework_error_is_in_it() -> None:
    listed = set(REGISTRY["codes"])

    declared = declared_codes(DOCUMENT)

    assert ANSWERED_BY_THE_FRAMEWORK | AWAITING_THE_FIRST_ROUTE | declared == listed
    assert not ANSWERED_BY_THE_FRAMEWORK & AWAITING_THE_FIRST_ROUTE


@pytest.mark.req("CTR-R8")
def test_a_code_in_the_document_is_listed_and_a_listed_code_is_declared_or_awaiting() -> None:
    declared = declared_codes(DOCUMENT)
    listed = set(REGISTRY["codes"])

    assert declared <= listed
    assert listed - declared - ANSWERED_BY_THE_FRAMEWORK == AWAITING_THE_FIRST_ROUTE - declared
    assert not declared & AWAITING_THE_FIRST_ROUTE, "remove the codes now declared from the list"


@pytest.mark.req("CTR-R8")
def test_the_code_of_a_field_the_application_can_answer_is_in_the_file() -> None:
    answered: set[FieldErrorCode] = set(PYDANTIC_FIELD_CODES.values())

    assert {code.code for code in answered} <= set(REGISTRY["field_codes"])


@pytest.mark.req("CTR-R8")
def test_no_code_is_written_by_hand_outside_the_generated_module() -> None:
    # `code_for_status` in `problems.py` re-uses the code of a class of status: the one place.
    allowed = {SOURCE / "core" / "problem_codes.py", SOURCE / "core" / "problems.py"}
    found = []
    for path in SOURCE.rglob("*.py"):
        if path in allowed:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in {"ProblemCode", "FieldErrorCode"}
            ):
                found.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert found == []


@pytest.mark.req("CTR-R9")
def test_every_route_of_the_document_refuses_an_unknown_query_parameter() -> None:
    # The refusal comes before the route runs, so no database is needed. A router built with a
    # plain `APIRouter` answers `200` or its own error here and fails the test.
    application = create_app(Settings(environment=Environment.TEST))
    client = TestClient(application, raise_server_exceptions=False, headers=CSRF_PROOF)
    operations = [
        (method, path) for path, item in application.openapi()["paths"].items() for method in item
    ]
    assert operations

    for method, path in operations:
        response = client.request(method, re.sub(r"\{[^}]*\}", "x", path), params={"zz": "1"})

        assert response.status_code == 422, f"{method} {path}"
        assert entries(response) == {(("query", "zz"), "unknown_parameter", "{}")}, path


class Title(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=8)
    count: int = Field(ge=1, le=10)


class Paging(BaseModel):
    limit: int = 10


def contract_application() -> FastAPI:
    application = create_app(Settings(environment=Environment.TEST))

    @application.post("/api/titles", operation_id="titles_create")
    async def create(body: Title) -> dict[str, str]:
        return {"title": body.title}

    @application.get("/api/titles", operation_id="titles_list")
    async def listing(page: Annotated[Paging, Query()], search: str = "") -> dict[str, int]:
        return {"limit": page.limit}

    return application


@pytest.fixture
def api() -> TestClient:
    return TestClient(contract_application(), raise_server_exceptions=False, headers=CSRF_PROOF)


def entries(response: Any) -> set[tuple[tuple[str | int, ...], str, str]]:
    """The entries of `errors` as a set: their order is not part of the contract."""
    return {
        (tuple(error["location"]), error["code"], json.dumps(error["params"], sort_keys=True))
        for error in response.json()["errors"]
    }


@pytest.mark.req("CTR-R9")
def test_a_body_that_is_not_json_is_a_400_with_one_entry_for_the_body(api: TestClient) -> None:
    response = api.post(
        "/api/titles", content=b'{"title": ', headers={"content-type": "application/json"}
    )

    assert (response.status_code, response.json()["code"]) == (400, "malformed_json")
    assert response.headers["content-type"] == PROBLEM_TYPE
    assert entries(response) == {(("body",), "invalid_json", "{}")}


@pytest.mark.req("CTR-R9")
@pytest.mark.parametrize("media_type", ["text/plain", "application/xml", "multipart/form-data"])
def test_a_body_of_another_media_type_is_a_415(api: TestClient, media_type: str) -> None:
    response = api.post(
        "/api/titles", content=b'{"title": "abc", "count": 1}', headers={"content-type": media_type}
    )

    assert (response.status_code, response.json()["code"]) == (415, "unsupported_media_type")
    assert response.headers["content-type"] == PROBLEM_TYPE


@pytest.mark.req("CTR-R9")
def test_a_json_media_type_with_a_charset_or_a_suffix_is_read(api: TestClient) -> None:
    for media_type in ("application/json; charset=utf-8", "application/merge-patch+json"):
        response = api.post(
            "/api/titles",
            content=b'{"title": "abc", "count": 1}',
            headers={"content-type": media_type},
        )

        assert response.status_code == 200, media_type


@pytest.mark.req("CTR-R9")
def test_an_unknown_query_parameter_is_a_422_that_names_each_one(api: TestClient) -> None:
    response = api.get("/api/titles", params={"search": "x", "color": "red", "size": "2"})

    assert (response.status_code, response.json()["code"]) == (422, "validation_failed")
    assert entries(response) == {
        (("query", "color"), "unknown_parameter", "{}"),
        (("query", "size"), "unknown_parameter", "{}"),
    }


@pytest.mark.req("CTR-R9")
def test_a_declared_query_parameter_is_accepted_whether_it_is_alone_or_in_a_query_model(
    api: TestClient,
) -> None:
    response = api.get("/api/titles", params={"search": "x", "limit": "3"})

    assert (response.status_code, response.json()) == (200, {"limit": 3})


@pytest.mark.req("CTR-R9")
def test_the_value_of_an_unknown_parameter_is_never_in_the_answer(api: TestClient) -> None:
    response = api.get("/api/titles", params={"hunter2 name": "hunter2-the-value"})

    assert "hunter2-the-value" not in response.text
    assert entries(response) == {(("query", "*"), "unknown_parameter", "{}")}


@pytest.mark.req("CTR-R10")
def test_a_body_with_a_shape_error_has_at_least_one_entry_whichever_the_fault(
    api: TestClient,
) -> None:
    faults = {
        "wrong type": ({"title": 5, "count": 1}, ("body", "title"), "invalid_type"),
        "missing field": ({"title": "abc"}, ("body", "count"), "required"),
        "unknown field": ({"title": "abc", "count": 1, "x": 1}, ("body", "x"), "unknown_field"),
    }
    for name, (body, location, code) in faults.items():
        response = api.post("/api/titles", json=body)

        assert response.status_code == 422, name
        assert response.json()["code"] == "validation_failed", name
        assert (location, code, "{}") in entries(response), name


@pytest.mark.req("CTR-R10")
def test_a_well_shaped_body_lists_every_violated_constraint_with_its_limit(
    api: TestClient,
) -> None:
    response = api.post("/api/titles", json={"title": "ab", "count": 11})

    assert response.status_code == 422
    assert entries(response) == {
        (("body", "title"), "string_too_short", '{"min_length": 3}'),
        (("body", "count"), "less_than_or_equal", '{"le": 10}'),
    }


@pytest.mark.req("CTR-R10")
def test_the_location_is_the_source_then_the_path_of_the_field(api: TestClient) -> None:
    body = api.post("/api/titles", json={"title": "ab", "count": 1})

    assert {location for location, _, _ in entries(body)} == {("body", "title")}


@pytest.mark.parametrize(
    ("content_type", "expected"),
    [
        ("application/json", True),
        ("Application/JSON; charset=utf-8", True),
        ("application/problem+json", True),
        ("text/json", False),
        ("text/plain", False),
        ("application/jsonx", False),
    ],
)
def test_which_media_types_are_json(content_type: str, expected: bool) -> None:
    assert is_json_media_type(content_type) is expected


def test_only_a_json_route_given_another_media_type_refuses_it() -> None:
    assert refuses_media_type(True, "text/plain")
    assert not refuses_media_type(True, None)
    assert not refuses_media_type(True, "application/json")
    assert not refuses_media_type(False, "text/plain")


def test_unknown_parameters_keep_the_order_received_and_name_each_once() -> None:
    assert unknown_parameters(["b", "a", "b", "ok"], {"ok"}) == ("b", "a")
