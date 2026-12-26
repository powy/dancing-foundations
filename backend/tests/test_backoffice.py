"""The backoffice is an application of its own, apart from the public one (ADR-0114, BKO-R1)."""

from typing import Any

import pytest
from csrf_proof import CSRF_PROOF
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Route

from app.backoffice import create_backoffice_app
from app.core.config import Settings
from app.core.openapi_names import component_problems, operation_id_problems
from app.main import create_app

OPERATOR_PREFIX = "/api/operator/"


def paths_of(application: FastAPI) -> set[str]:
    """Every path the application routes, those left out of its document included."""
    # FastAPI wraps each included router, which keeps the routes it was given.
    routers = [
        application.router,
        *(getattr(r, "original_router", None) for r in application.routes),
    ]
    return {
        route.path
        for router in routers
        if router is not None
        for route in router.routes
        if isinstance(route, Route)
    }


@pytest.fixture
def document(test_settings: Settings) -> dict[str, Any]:
    return create_backoffice_app(test_settings).openapi()


@pytest.mark.req("BKO-R1")
def test_the_public_application_serves_no_operator_route(test_settings: Settings) -> None:
    public = create_app(test_settings)

    assert not [path for path in paths_of(public) if path.startswith(OPERATOR_PREFIX)]
    answer = TestClient(public, headers=CSRF_PROOF).post(f"{OPERATOR_PREFIX}auth/factors/totp")
    assert answer.status_code == 404


@pytest.mark.req("BKO-R1")
def test_the_backoffice_serves_the_operators_routes_and_the_health_addresses_only(
    test_settings: Settings,
) -> None:
    backoffice = create_backoffice_app(test_settings)
    client = TestClient(backoffice)

    operator_paths = {path for path in paths_of(backoffice) if path.startswith(OPERATOR_PREFIX)}
    assert operator_paths
    assert paths_of(backoffice) - operator_paths == {"/healthz", "/readyz"}
    assert client.get("/healthz").status_code == 200
    for path in ("/api/config", "/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_a_request_without_the_proof_of_its_origin_is_refused(test_settings: Settings) -> None:
    client = TestClient(create_backoffice_app(test_settings))

    answer = client.post(f"{OPERATOR_PREFIX}auth/factors/totp")

    assert (answer.status_code, answer.json()["code"]) == (403, "csrf_failed")


@pytest.mark.req("CTR-R4")
@pytest.mark.req("CTR-R5")
def test_the_names_of_its_document_follow_the_rules_of_the_contract(
    document: dict[str, Any],
) -> None:
    assert operation_id_problems(document) == []
    assert component_problems(document) == []
