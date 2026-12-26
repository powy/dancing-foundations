"""The engine and the session factory (ADR-0009): their settings, with no database.

Building an engine opens no connection, so these run without a server. The same settings
are read back from a live connection in `tests/database/`.
"""

import tomllib
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy.pool import QueuePool

from app.core.config import Environment, Settings
from app.core.database import (
    DatabaseNotConfiguredError,
    create_database_engine,
    create_session_factory,
)

URL = SecretStr("postgresql+psycopg://user:password@127.0.0.1:1/unreachable")


def settings_with_pool(**pool: float) -> Settings:
    return Settings.model_validate({"environment": Environment.TEST, "database_url": URL, **pool})


def test_the_engine_takes_its_pool_settings_from_the_settings() -> None:
    engine = create_database_engine(
        settings_with_pool(
            database_pool_size=3,
            database_max_overflow=2,
            database_pool_timeout_seconds=1.5,
            database_pool_recycle_seconds=60,
        )
    )

    pool = engine.sync_engine.pool
    assert isinstance(pool, QueuePool)
    assert (pool.size(), pool._max_overflow, pool.timeout()) == (3, 2, 1.5)  # noqa: SLF001
    assert pool._recycle == 60  # noqa: SLF001


def test_the_pool_has_explicit_defaults() -> None:
    settings = settings_with_pool()

    assert (settings.database_pool_size, settings.database_max_overflow) == (10, 5)
    assert settings.database_pool_timeout_seconds == 5.0


def test_the_engine_needs_a_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_DATABASE_URL", raising=False)
    with pytest.raises(DatabaseNotConfiguredError, match="APP_DATABASE_URL"):
        create_database_engine(Settings(environment=Environment.TEST))


def test_the_password_does_not_show_in_the_settings() -> None:
    assert "password" not in repr(settings_with_pool())


def test_a_session_keeps_its_objects_loaded_after_a_commit() -> None:
    engine = create_database_engine(settings_with_pool())

    session = create_session_factory(engine)()

    assert session.sync_session.expire_on_commit is False


def test_the_migration_task_applies_every_series(repository_root: Path) -> None:
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]

    assert tasks["migrate:fastapi"]["run"].endswith("alembic upgrade heads")


@pytest.mark.parametrize(
    "setting",
    [
        {"database_pool_size": 0},
        {"database_max_overflow": -1},
        {"database_pool_timeout_seconds": 0},
        {"database_pool_recycle_seconds": 0},
    ],
)
def test_a_pool_setting_that_removes_a_limit_is_refused(setting: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        settings_with_pool(**setting)
