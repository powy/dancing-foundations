"""The engine against a live server: UTC on every connection, and the pool's limits (ADR-0009)."""

import asyncio

import pytest
from database_server import ClonedDatabase
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Environment, Settings
from app.core.database import create_database_engine, create_session_factory

pytestmark = [pytest.mark.database, pytest.mark.real_commit]


def engine_for(url: str, **pool: float) -> AsyncEngine:
    settings = Settings.model_validate(
        {"environment": Environment.TEST, "database_url": SecretStr(url), **pool}
    )
    return create_database_engine(settings)


def test_every_connection_reads_and_writes_in_utc(cloned_database: ClonedDatabase) -> None:
    # The database's own default is another zone: the connection's option must win.
    asyncio.run(set_database_time_zone(cloned_database, "Asia/Tokyo"))

    async def read_time_zone() -> str:
        engine = engine_for(cloned_database.application_url)
        try:
            async with engine.connect() as connection:
                return str((await connection.execute(text("SHOW timezone"))).scalar_one())
        finally:
            await engine.dispose()

    assert asyncio.run(read_time_zone()) == "UTC"


async def set_database_time_zone(database: ClonedDatabase, time_zone: str) -> None:
    engine = engine_for(database.owner_url)
    try:
        async with engine.connect() as connection:
            await connection.execution_options(isolation_level="AUTOCOMMIT")
            await connection.execute(
                text(f"ALTER DATABASE \"{database.name}\" SET timezone TO '{time_zone}'")
            )
    finally:
        await engine.dispose()


def test_a_request_waits_for_a_connection_then_fails_instead_of_hanging(
    cloned_database: ClonedDatabase,
) -> None:
    async def take_two_connections() -> None:
        engine = engine_for(
            cloned_database.application_url,
            database_pool_size=1,
            database_max_overflow=0,
            database_pool_timeout_seconds=0.3,
        )
        try:
            async with engine.connect():
                async with engine.connect():
                    pass
        finally:
            await engine.dispose()

    with pytest.raises(PoolTimeoutError, match="timeout 0.30"):
        asyncio.run(take_two_connections())


def test_a_session_from_the_factory_reads_a_row(cloned_database: ClonedDatabase) -> None:
    async def read_one() -> int:
        engine = engine_for(cloned_database.application_url)
        try:
            async with create_session_factory(engine)() as session:
                return int((await session.execute(text("SELECT 1"))).scalar_one())
        finally:
            await engine.dispose()

    assert asyncio.run(read_one()) == 1
