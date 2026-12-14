"""The application starts from typed settings, answers `/healthz` and builds with no database."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Environment, Settings
from app.main import create_app


def test_healthz_answers_that_the_process_is_alive(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_the_application_keeps_the_settings_it_was_built_from(test_settings: Settings) -> None:
    application = create_app(test_settings)

    assert application.state.settings is test_settings


def test_the_openapi_schema_lists_the_health_check(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    assert schema["paths"]["/healthz"]["get"]["operationId"] == "get_liveness"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_a_production_application_does_not_serve_its_documentation(path: str) -> None:
    production_application = create_app(Settings(environment=Environment.PRODUCTION))

    with TestClient(production_application) as production_client:
        assert production_client.get(path).status_code == 404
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
