"""The checks before routing: one transport, and CSRF on every unsafe request (ADR-0018)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from foundation_auth.csrf import CSRF_HEADER

from app.core.config import Environment, Settings
from app.core.session_guard import is_api_path
from app.main import create_app

ORIGIN = "http://testserver"
PROOF = {"Origin": ORIGIN, CSRF_HEADER: "1"}


def application() -> FastAPI:
    app = create_app(Settings(environment=Environment.TEST))

    @app.post("/api/changes", operation_id="changes")
    async def changes() -> dict[str, str]:
        return {"changed": "yes"}

    @app.get("/api/reads", operation_id="reads")
    async def reads() -> dict[str, str]:
        return {"read": "yes"}

    return app


@pytest.fixture
def api() -> TestClient:
    return TestClient(application())


def refused(response_json: dict[str, object]) -> None:
    assert response_json["code"] == "csrf_failed"
    assert response_json["status"] == 403


@pytest.mark.req("CASE-SESSION-006")
def test_an_unsafe_request_with_its_origin_and_header_reaches_the_route(api: TestClient) -> None:
    response = api.post("/api/changes", headers=PROOF)

    assert response.status_code == 200


@pytest.mark.req("CASE-SESSION-006")
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": ORIGIN},
        {CSRF_HEADER: "1", "Cookie": "__Host-session=anything"},
        {CSRF_HEADER: "1", "Cookie": "other=anything"},
        {CSRF_HEADER: "1", "Cookie": ""},
        {"Origin": "http://evil.example", CSRF_HEADER: "1"},
        {"Origin": "null", CSRF_HEADER: "1"},
        {"Origin": "", CSRF_HEADER: "1"},
    ],
)
def test_an_unsafe_request_without_its_proof_is_refused_before_the_route(
    api: TestClient, headers: dict[str, str]
) -> None:
    response = api.post("/api/changes", headers=headers)

    assert response.headers["content-type"] == "application/problem+json"
    refused(response.json())


@pytest.mark.req("CASE-SESSION-006")
@pytest.mark.parametrize("credentials", [{}, {"Authorization": "Bearer bogus"}])
def test_an_unsafe_request_with_neither_origin_nor_cookie_reaches_the_route(
    api: TestClient, credentials: dict[str, str]
) -> None:
    response = api.post("/api/changes", headers={CSRF_HEADER: "1", **credentials})

    assert response.status_code == 200


@pytest.mark.req("CASE-SESSION-006")
def test_a_request_to_a_route_that_does_not_exist_is_refused_too(api: TestClient) -> None:
    refused(api.post("/api/nothing-here").json())


@pytest.mark.req("CASE-SESSION-006")
@pytest.mark.parametrize(
    "path", ["http://testserver//api/changes", "http://testserver///api/changes", "/api/changes/"]
)
def test_the_guard_reads_the_address_as_the_frontend_does(api: TestClient, path: str) -> None:
    refused(api.post(path).json())


@pytest.mark.req("CASE-SESSION-006")
def test_the_root_path_is_not_part_of_the_address_the_guard_reads() -> None:
    assert is_api_path("/prefix/api/x", "/prefix")
    assert not is_api_path("/prefix/other", "/prefix")
    assert not is_api_path("/apix")


@pytest.mark.req("CASE-SESSION-006")
def test_a_refusal_carries_the_request_identifier_and_names_no_reason(api: TestClient) -> None:
    response = api.post("/api/changes", headers={"Origin": "http://evil.example"})

    body = response.json()
    assert body["request_id"] == response.headers["x-request-id"]
    assert "evil" not in response.text
    assert body["params"] == {}
    assert body["errors"] == []


@pytest.mark.req("CASE-SESSION-006")
def test_a_safe_request_needs_no_proof(api: TestClient) -> None:
    assert api.get("/api/reads").status_code == 200


@pytest.mark.req("CASE-SESSION-006")
def test_only_the_api_is_checked(api: TestClient) -> None:
    # The frontend's pages and the health checks are not under `/api`.
    assert api.post("/healthz").status_code == 405


@pytest.mark.req("CASE-SESSION-005")
def test_a_session_cookie_with_a_bearer_header_is_refused_even_on_a_safe_request(
    api: TestClient,
) -> None:
    response = api.get(
        "/api/reads",
        headers={"Authorization": "Bearer bogus", "Cookie": "__Host-session=anything"},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "bad_request"


@pytest.mark.req("CASE-SESSION-005")
def test_a_bogus_bearer_header_does_not_switch_the_csrf_check_off(api: TestClient) -> None:
    response = api.post("/api/changes", headers={"Authorization": "Bearer bogus"})

    refused(response.json())


@pytest.mark.req("CASE-SESSION-005")
def test_the_cookie_with_a_bearer_header_is_refused_before_the_csrf_check(api: TestClient) -> None:
    response = api.post(
        "/api/changes",
        headers={"Authorization": "Bearer bogus", "Cookie": "__Host-session=x", **PROOF},
    )

    assert response.status_code == 400


@pytest.mark.req("CASE-SESSION-005")
def test_the_cookie_is_the_one_of_the_settings() -> None:
    plain = create_app(
        Settings(
            environment=Environment.TEST, session_cookie_name="session", session_cookie_secure=False
        )
    )
    api = TestClient(plain)

    refused_response = api.get(
        "/api/config", headers={"Authorization": "Bearer x", "Cookie": "session=1"}
    )
    other_cookie = api.get(
        "/api/config", headers={"Authorization": "Bearer x", "Cookie": "__Host-session=1"}
    )

    assert refused_response.status_code == 400
    assert other_cookie.status_code == 200
