"""`GET /api/config` gives the frontend its flags and languages, and nothing else (ADR-0082)."""

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import Environment, Settings, load_settings
from app.core.flags import FlagDefinition
from app.core.public_config import build_public_config
from app.main import create_app

DISTINCT_WORD = "placeholder-not-a-real-secret"
SEEN = FlagDefinition(
    name="new_dashboard",
    description="A dashboard still being built.",
    reference="docs/specs/EXAMPLE-dashboard.md",
    frontend=True,
)
SEEN_OFF = FlagDefinition(
    name="new_reports",
    description="Reports still being built.",
    reference="docs/specs/EXAMPLE-reports.md",
    frontend=True,
)
BACKEND_ONLY = FlagDefinition(
    name="new_export",
    description="An export still being built.",
    reference="docs/specs/EXAMPLE-export.md",
)


def test_the_answer_is_public_and_lists_the_declared_values(client: TestClient) -> None:
    response = client.get("/api/config")

    assert response.status_code == 200
    assert response.json() == {"flags": {}, "enabled_languages": ["en"]}


def test_the_answer_is_revalidated_before_use(client: TestClient) -> None:
    assert client.get("/api/config").headers["cache-control"] == "no-cache"


def test_the_schema_names_the_operation(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    assert schema["paths"]["/api/config"]["get"]["operationId"] == "get_public_config"


def test_only_the_flags_marked_for_the_frontend_are_given_with_their_state() -> None:
    settings = Settings(environment=Environment.TEST, enabled_flags=frozenset({"new_dashboard"}))

    config = build_public_config(settings, (SEEN, SEEN_OFF, BACKEND_ONLY))

    assert config.flags == {"new_dashboard": True, "new_reports": False}


def test_a_backend_only_flag_is_not_named_even_when_on() -> None:
    settings = Settings(environment=Environment.TEST, enabled_flags=frozenset({"new_export"}))

    assert build_public_config(settings, (BACKEND_ONLY,)).flags == {}


def test_a_secret_of_the_settings_never_reaches_the_answer() -> None:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(f"postgresql://user:{DISTINCT_WORD}@host/db"),
    )

    body = TestClient(create_app(settings)).get("/api/config").text

    assert DISTINCT_WORD not in body
    assert "postgresql" not in body


def test_the_languages_come_from_the_variable_the_frontend_build_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENABLED_LOCALES", "en, fr")

    client = TestClient(create_app(load_settings()))

    assert client.get("/api/config").json()["enabled_languages"] == ["en", "fr"]


def test_english_is_the_language_when_nothing_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ENABLED_LOCALES", raising=False)

    assert load_settings().enabled_locales == ("en",)


@pytest.mark.parametrize("value", ["", "en,,fr", "en,en", "English", "en;fr", "EN"])
def test_a_wrong_language_list_is_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENABLED_LOCALES", value)

    with pytest.raises(ValidationError):
        load_settings()
