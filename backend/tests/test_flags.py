"""Release flags: resolved once, logged at start, checked at the edge (ADR-0089).

No flag is declared yet, so the flag used here exists in these tests only.
"""

import io
import json
import logging

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.config import Environment, Settings, load_settings
from app.core.flags import (
    FLAGS,
    FlagDefinition,
    flag_state,
    log_flag_state,
    require_flag,
    resolve_enabled_flags,
)
from app.core.logs import configure_logging
from app.main import create_app

UNFINISHED = FlagDefinition(
    name="unfinished_report",
    description="A report page still being built.",
    reference="docs/specs/EXAMPLE-report.md",
)
ON_BY_DEFAULT = FlagDefinition(
    name="already_released",
    description="Released, waiting to be removed.",
    reference="docs/specs/EXAMPLE-released.md",
    default=True,
)


def application_with_the_flagged_route(enabled: frozenset[str]) -> FastAPI:
    application = create_app(Settings(environment=Environment.TEST, enabled_flags=enabled))
    router = APIRouter()

    @router.get(
        "/flagged", operation_id="flags_read", dependencies=[Depends(require_flag(UNFINISHED))]
    )
    def flagged() -> dict[str, str]:
        return {"status": "built"}

    application.include_router(router)
    return application


def test_the_only_flag_of_the_foundation_is_the_one_of_sign_up_and_it_is_off_by_default() -> None:
    assert [flag.name for flag in FLAGS] == ["sign_up"]
    assert not FLAGS[0].default


def test_a_route_behind_a_flag_that_is_off_answers_not_found() -> None:
    client = TestClient(application_with_the_flagged_route(frozenset()))

    response = client.get("/flagged")

    assert response.status_code == 404
    # The answer of a route that does not exist, so nothing tells the flag is there: only the
    # request's own identifier differs (ADR-0083).
    unknown = client.get("/nothing-here").json()
    assert {**response.json(), "request_id": None} == {**unknown, "request_id": None}


def test_a_route_behind_a_flag_that_is_on_answers() -> None:
    client = TestClient(application_with_the_flagged_route(frozenset({UNFINISHED.name})))

    response = client.get("/flagged")

    assert response.status_code == 200
    assert response.json() == {"status": "built"}


def test_the_api_schema_is_the_same_whether_the_flag_is_on_or_off() -> None:
    off = application_with_the_flagged_route(frozenset()).openapi()
    on = application_with_the_flagged_route(frozenset({UNFINISHED.name})).openapi()

    assert "/flagged" in off["paths"]
    assert off == on


def test_the_state_of_every_declared_flag_is_written_to_the_start_up_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="app.core.flags"):
        log_flag_state((UNFINISHED, ON_BY_DEFAULT), frozenset({ON_BY_DEFAULT.name}))

    (record,) = caplog.records
    assert record.__dict__["flags_on"] == [ON_BY_DEFAULT.name]
    assert record.__dict__["flags_off"] == [UNFINISHED.name]


def test_a_flag_with_a_sensitive_looking_name_is_still_logged_by_name() -> None:
    sensitive = FlagDefinition(name="token_refresh", description="d", reference="r")
    stream = io.StringIO()
    configure_logging("INFO", stream)

    log_flag_state((sensitive,), frozenset())

    line = json.loads(stream.getvalue().splitlines()[-1])
    assert line["flags_off"] == ["token_refresh"]


def test_the_state_follows_the_declaration_order() -> None:
    state = flag_state((ON_BY_DEFAULT, UNFINISHED), frozenset())

    assert list(state) == [ON_BY_DEFAULT.name, UNFINISHED.name]


def test_a_flag_is_off_unless_its_default_or_its_variable_says_otherwise() -> None:
    definitions = (UNFINISHED, ON_BY_DEFAULT)

    assert resolve_enabled_flags(definitions, {}, all_on=False) == {ON_BY_DEFAULT.name}
    assert resolve_enabled_flags(
        definitions, {"FLAG_UNFINISHED_REPORT": "true", "FLAG_ALREADY_RELEASED": "0"}, all_on=False
    ) == {UNFINISHED.name}


def test_every_flag_is_on_in_the_test_configuration_unless_its_variable_says_off() -> None:
    definitions = (UNFINISHED, ON_BY_DEFAULT)

    assert resolve_enabled_flags(definitions, {}, all_on=True) == {
        UNFINISHED.name,
        ON_BY_DEFAULT.name,
    }
    assert resolve_enabled_flags(definitions, {"FLAG_UNFINISHED_REPORT": "false"}, all_on=True) == {
        ON_BY_DEFAULT.name
    }


def test_a_variable_that_is_not_a_boolean_is_refused_without_repeating_its_value() -> None:
    with pytest.raises(ValueError, match="FLAG_UNFINISHED_REPORT must be") as refusal:
        resolve_enabled_flags((UNFINISHED,), {"FLAG_UNFINISHED_REPORT": "perhaps"}, all_on=False)

    assert "perhaps" not in str(refusal.value)


@pytest.mark.parametrize("name", ["", "Report", "two-words", "_leading", "trailing_", "a__b"])
def test_a_flag_name_must_be_snake_case(name: str) -> None:
    with pytest.raises(ValueError, match="snake_case"):
        FlagDefinition(name=name, description="x", reference="y")


def test_a_flag_needs_a_description_and_a_link() -> None:
    with pytest.raises(ValueError, match="description and a link"):
        FlagDefinition(name="a_flag", description=" ", reference="docs/specs/X.md")


def test_the_settings_of_a_test_process_have_every_declared_flag_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "test")
    monkeypatch.setattr("app.core.config.FLAGS", (UNFINISHED, ON_BY_DEFAULT))

    settings = load_settings({"FLAG_ALREADY_RELEASED": "false"})

    assert settings.enabled_flags == {UNFINISHED.name}


def test_the_settings_of_a_production_process_take_the_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    monkeypatch.setattr("app.core.config.FLAGS", (UNFINISHED, ON_BY_DEFAULT))

    assert load_settings({}).enabled_flags == {ON_BY_DEFAULT.name}
