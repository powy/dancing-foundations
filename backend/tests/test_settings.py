"""The settings are typed, read from `APP_*` variables and immutable (ADR-0047)."""

import pytest
from pydantic import ValidationError

from app.core.config import Environment, Settings, load_settings


def test_a_process_with_no_configuration_is_a_production_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)

    assert load_settings().environment is Environment.PRODUCTION


def test_the_environment_is_read_from_its_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "development")

    assert load_settings().environment is Environment.DEVELOPMENT


def test_an_unknown_environment_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "staging")

    with pytest.raises(ValidationError):
        load_settings()


def test_the_settings_cannot_be_changed() -> None:
    settings = Settings(environment=Environment.TEST)

    with pytest.raises(ValidationError):
        settings.environment = Environment.PRODUCTION  # type: ignore[misc]


def test_argon2_memory_below_eight_kib_per_lane_stops_the_start_naming_the_setting() -> None:
    with pytest.raises(ValueError, match="APP_ARGON2_MEMORY_KIB"):
        Settings(argon2_memory_kib=8, argon2_parallelism=2)
