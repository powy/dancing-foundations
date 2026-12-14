"""The application's settings, read once at start into a typed, immutable value (ADR-0047)."""

from enum import StrEnum

from pydantic import NonNegativeInt, PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Values come from `APP_*` environment variables; a missing one takes the default here.

    Defaults are the safest reading: a process started with no configuration is a
    production one, and no database credential is guessed. Development and tests say so
    explicitly.
    """

    model_config = SettingsConfigDict(env_prefix="APP_", frozen=True)

    environment: Environment = Environment.PRODUCTION

    # The API connects as the application role; only the migration step holds the owner
    # role's URL (ADR-0081). Neither is needed to import the application (ADR-0029).
    database_url: SecretStr | None = None
    migration_database_url: SecretStr | None = None
    # The role the migrations grant rights to, which they cannot read from a URL they do not
    # hold (ADR-0081).
    database_application_role: str | None = None

    # Explicit pool settings (ADR-0009): a request waiting for a connection fails after
    # `database_pool_timeout_seconds` instead of showing as unexplained latency. SQLAlchemy
    # reads a size of 0 and an overflow of -1 as "no limit", so the types refuse them.
    database_pool_size: PositiveInt = 10
    database_max_overflow: NonNegativeInt = 5
    database_pool_timeout_seconds: PositiveFloat = 5.0
    # A connection older than this is replaced, so one dropped by a firewall or a
    # restarted server is not handed out.
    database_pool_recycle_seconds: PositiveInt = 1800

    # `/readyz` waits this long for the database (ADR-0080: one to two seconds), so a slow
    # database fails the probe instead of hanging it.
    readiness_timeout_seconds: PositiveFloat = 1.5


def load_settings() -> Settings:
    return Settings()
