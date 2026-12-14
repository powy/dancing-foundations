"""The application's settings, read once at start into a typed, immutable value (ADR-0047)."""

from enum import StrEnum

from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Values come from `APP_*` environment variables; a missing one takes the default here.

    Defaults are the safest reading: a process started with no configuration is a
    production one. Development and tests say so explicitly.
    """

    model_config = SettingsConfigDict(env_prefix="APP_", frozen=True)

    environment: Environment = Environment.PRODUCTION


def load_settings() -> Settings:
    return Settings()
