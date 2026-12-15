"""The application starts from typed settings, answers `/healthz` and builds with no database."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.config import Environment, Settings
from app.core.database import DatabaseNotConfiguredError
from app.core.startup import PROJECT_NAME
from app.main import create_app


def test_healthz_answers_that_the_process_is_alive(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_the_application_keeps_the_settings_it_was_built_from(test_settings: Settings) -> None:
    application = create_app(test_settings)

    assert application.state.settings is test_settings


def test_the_openapi_schema_lists_the_health_checks(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    assert schema["paths"]["/healthz"]["get"]["operationId"] == "health_liveness"
    assert schema["paths"]["/readyz"]["get"]["operationId"] == "health_readiness"


def test_an_application_with_no_database_url_refuses_to_start(test_settings: Settings) -> None:
    # A process with nothing to check must not take traffic (ADR-0080).
    with pytest.raises(DatabaseNotConfiguredError):
        with TestClient(create_app(test_settings)):
            pass


def test_the_application_code_and_the_first_migration_name_the_same_project(
    backend_root: Path,
) -> None:
    revision_files = sorted((backend_root / "migrations/app/versions").glob("*.py"))
    assert revision_files
    assert f'PROJECT_NAME = "{PROJECT_NAME}"' in revision_files[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_a_production_application_does_not_serve_its_documentation(path: str) -> None:
    production_application = create_app(Settings(environment=Environment.PRODUCTION))

    assert TestClient(production_application).get(path).status_code == 404
    assert "/healthz" in production_application.openapi()["paths"]


def test_importing_the_application_needs_no_environment_and_no_database(
    backend_root: Path,
) -> None:
    # A bare environment: no `APP_*` variable, no database address, no service running.
    # The schema is produced from the imported application, as the client generation does
    # (ADR-0029).
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json; from app.main import app; print(json.dumps(app.openapi()))",
        ],
        capture_output=True,
        text=True,
        cwd=backend_root,
        env={"PATH": "/usr/bin:/bin"},
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "/healthz" in json.loads(completed.stdout)["paths"]


def test_every_route_names_its_operation(client: TestClient) -> None:
    # The operation identifier names the generated client's function: FastAPI's fallback
    # (`get_liveness_healthz_get`; ADR-0120) would rename it with the path (ADR-0029).
    unnamed = [
        route.path
        for route in client.app.routes  # type: ignore[attr-defined]
        if isinstance(route, APIRoute) and route.operation_id is None
    ]

    assert unnamed == []


def test_the_schema_export_is_the_same_text_every_time_and_needs_no_environment(
    backend_root: Path,
) -> None:
    def export() -> str:
        completed = subprocess.run(
            [sys.executable, "-m", "app.export_openapi"],
            capture_output=True,
            text=True,
            cwd=backend_root,
            env={"PATH": "/usr/bin:/bin"},
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        return completed.stdout

    first = export()

    assert "/healthz" in json.loads(first)["paths"]
    assert export() == first
