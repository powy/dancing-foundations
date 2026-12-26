"""The API serves the built frontend with ADR-0082's routing and caching, and C10's headers."""

from pathlib import Path

import pytest
from csrf_proof import CSRF_PROOF
from fastapi.testclient import TestClient

from app.core.config import Environment, Settings
from app.core.frontend import FrontendNotBuiltError, is_fingerprinted
from app.core.security_headers import CONTENT_SECURITY_POLICY
from app.main import create_app

FINGERPRINTED_SCRIPT = "assets/index-Bbtd8gM3.js"
PAGE = "<!doctype html><title>App</title>"


@pytest.fixture
def built_frontend(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(PAGE, encoding="utf-8")
    (tmp_path / FINGERPRINTED_SCRIPT).write_text("export {};", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    return tmp_path


@pytest.fixture
def served(built_frontend: Path) -> TestClient:
    settings = Settings(environment=Environment.TEST, frontend_directory=built_frontend)
    # `/readyz` needs the database the lifespan opens: here it fails, which still isn't the page.
    return TestClient(create_app(settings), raise_server_exceptions=False, headers=CSRF_PROOF)


@pytest.mark.parametrize("path", ["/", "/health", "/o/some-id/items", "/legal/privacy"])
def test_a_page_address_receives_the_page_to_check_before_each_use(
    served: TestClient, path: str
) -> None:
    response = served.get(path)

    assert response.status_code == 200
    assert response.text == PAGE
    assert response.headers["cache-control"] == "no-cache"


def test_a_page_navigation_by_head_receives_the_headers_of_the_page(served: TestClient) -> None:
    response = served.head("/health")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


def test_a_fingerprinted_file_is_cached_for_a_year(served: TestClient) -> None:
    response = served.get(f"/{FINGERPRINTED_SCRIPT}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_a_file_with_no_fingerprint_is_checked_before_each_use(served: TestClient) -> None:
    response = served.get("/favicon.svg")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize(
    "path", ["/assets/missing-AAAAAAAA.js", "/assets/", "/missing.js", "/logo.png", "/a/b.css"]
)
def test_a_missing_built_file_is_a_404_never_cached(served: TestClient, path: str) -> None:
    response = served.get(path)

    assert response.status_code == 404
    assert PAGE not in response.text
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/api", "/api/", "/api/unknown", "/api/orgs/1/things"])
def test_an_unknown_address_under_api_is_never_the_page(served: TestClient, path: str) -> None:
    response = served.get(path)

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert response.headers["content-type"] == "application/problem+json"
    assert PAGE not in response.text


@pytest.mark.parametrize(
    "path",
    ["/healthz", "/readyz", "/docs", "/redoc", "/openapi.json", "/healthz/", "/docs/anything"],
)
def test_a_reserved_address_the_frontend_receives_is_never_the_page(
    served: TestClient, path: str
) -> None:
    # What lies under a reserved address reaches the frontend's route: the answer is the
    # backend's `405`, not the page.
    response = served.get(path.rstrip("/") + "/x")

    assert response.status_code == 405
    assert response.text != PAGE


@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
def test_head_on_a_health_check_is_not_answered_with_the_page(
    served: TestClient, path: str
) -> None:
    # The health routes take `GET` only, so `HEAD` reaches the frontend's route.
    assert served.head(path).status_code == 405


def test_an_unsupported_method_is_not_answered_with_the_page(served: TestClient) -> None:
    assert served.post("/healthz").status_code == 405
    assert served.post("/health").status_code == 405


@pytest.mark.parametrize("method", ["get", "post", "patch", "delete"])
@pytest.mark.parametrize("path", ["/api/unknown", "http://testserver//api/unknown", "/api"])
def test_an_unknown_api_address_is_a_404_whatever_the_method(
    served: TestClient, method: str, path: str
) -> None:
    assert getattr(served, method)(path).status_code == 404


@pytest.mark.parametrize(("path", "status"), [("/%00", 200), ("/assets/a%00.js", 404)])
def test_a_null_byte_in_the_path_is_answered_not_an_error(
    served: TestClient, path: str, status: int
) -> None:
    response = served.get(path)

    assert response.status_code == status
    assert "content-security-policy" in response.headers


def test_the_frontend_route_is_the_last_one(built_frontend: Path) -> None:
    settings = Settings(environment=Environment.TEST, frontend_directory=built_frontend)
    last_router = create_app(settings).router.routes[-1].original_router  # type: ignore[attr-defined]

    assert last_router.routes[-1].path == "/{path:path}"


@pytest.mark.parametrize(
    "path", ["/%2e%2e/secret.txt", "/assets/%2e%2e/%2e%2e/secret.txt", "/%2e%2e%2fsecret.txt"]
)
def test_a_path_cannot_leave_the_built_folder(
    built_frontend: Path, served: TestClient, path: str
) -> None:
    (built_frontend.parent / "secret.txt").write_text("secret", encoding="utf-8")

    response = served.get(path)

    assert "secret" not in response.text
    assert response.status_code in {404, 200}
    assert response.text == PAGE or response.json()["code"] == "not_found"


def test_the_health_check_answers_before_the_frontend(served: TestClient) -> None:
    assert served.get("/healthz").json() == {"status": "ok"}


def test_the_frontend_is_not_in_the_api_schema(served: TestClient) -> None:
    assert set(served.get("/openapi.json").json()["paths"]) == {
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


def test_without_a_folder_nothing_is_served(client: TestClient) -> None:
    assert client.get("/health").status_code == 404


def test_a_folder_with_no_page_stops_the_start(tmp_path: Path) -> None:
    settings = Settings(environment=Environment.TEST, frontend_directory=tmp_path)

    with pytest.raises(FrontendNotBuiltError):
        create_app(settings)


@pytest.mark.parametrize(
    ("relative_path", "expected"),
    [
        ("assets/index-Bbtd8gM3.js", True),
        ("assets/index-9BzbtdX_.css", True),
        ("assets/chunk-abc12345.min.js", True),
        ("assets/index.js", False),
        ("assets/index-short.js", False),
        ("index-Bbtd8gM3.js", False),
        ("favicon.svg", False),
    ],
)
def test_only_a_file_named_with_a_fingerprint_in_assets_is_immutable(
    relative_path: str, expected: bool
) -> None:
    assert is_fingerprinted(relative_path) is expected


@pytest.mark.parametrize(
    "path",
    ["/", "/health", "/healthz", "/api/unknown", FINGERPRINTED_SCRIPT, "/missing.js"],
)
def test_every_response_carries_the_security_headers(served: TestClient, path: str) -> None:
    response = served.get(path)

    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert response.headers["strict-transport-security"] == "max-age=63072000; includeSubDomains"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_an_api_response_without_the_frontend_carries_them_too(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert response.headers["x-frame-options"] == "DENY"


def test_the_policy_is_the_one_of_the_record() -> None:
    assert CONTENT_SECURITY_POLICY == (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; "
        "form-action 'self'; frame-ancestors 'none'"
    )


def test_the_policy_opens_nothing_to_another_origin() -> None:
    directives = dict(directive.split(" ", 1) for directive in CONTENT_SECURITY_POLICY.split("; "))

    assert directives["default-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"
    assert directives["object-src"] == "'none'"
    assert "'unsafe-inline'" not in CONTENT_SECURITY_POLICY
    assert "'unsafe-eval'" not in CONTENT_SECURITY_POLICY
    assert "http" not in CONTENT_SECURITY_POLICY


def test_the_documentation_pages_have_their_own_policy_and_the_rest_do_not(
    client: TestClient,
) -> None:
    docs = client.get("/docs").headers["content-security-policy"]
    schema = client.get("/openapi.json").headers["content-security-policy"]

    assert "cdn.jsdelivr.net" in docs
    assert schema == CONTENT_SECURITY_POLICY


def test_a_production_application_has_no_policy_for_documentation_it_does_not_serve() -> None:
    production = TestClient(create_app(Settings(environment=Environment.PRODUCTION)))

    response = production.get("/docs")

    assert response.status_code == 404
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY


def test_the_built_page_has_nothing_the_policy_would_block(repository_root: Path) -> None:
    # The page and the entry script come from this origin: no inline script, style or handler.
    page = (repository_root / "frontend/index.html").read_text(encoding="utf-8")
    inline_script = [line for line in page.splitlines() if "<script" in line and "src=" not in line]

    assert inline_script == []
    assert "<style" not in page
    assert " style=" not in page
    assert " onload=" not in page
    assert "https://" not in page
