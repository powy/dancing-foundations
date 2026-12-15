"""Helpers of the tests that read and write a cloned database as the application and the owner."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import sqlalchemy as sa
from database_server import ClonedDatabase
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Environment, Settings
from app.core.database import create_database_engine, create_session_factory


def engine_for(database: ClonedDatabase) -> AsyncEngine:
    settings = Settings(
        environment=Environment.TEST, database_url=SecretStr(database.application_url)
    )
    return create_database_engine(settings)


def owner_query(database: ClonedDatabase, statement: str) -> list[tuple[object, ...]]:
    engine = sa.create_engine(database.owner_url)
    try:
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement))
            return [tuple(row) for row in result] if result.returns_rows else []
    finally:
        engine.dispose()


@asynccontextmanager
async def business_session(database: ClonedDatabase) -> AsyncIterator[AsyncSession]:
    """A session as the application role, on a table that stands for the business data."""
    engine = engine_for(database)
    try:
        async with create_session_factory(engine)() as session:
            yield session
    finally:
        await engine.dispose()
