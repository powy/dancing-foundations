"""The unit of work of the consumer: one transaction, committed when the block ends (ADR-0009)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


@asynccontextmanager
async def unit_of_work(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Open a session and its transaction; commit at the end, roll back when the block raises."""
    async with AsyncSession(engine, expire_on_commit=False) as session, session.begin():
        yield session
