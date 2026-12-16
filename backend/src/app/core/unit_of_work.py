"""The unit of work: the one block a transaction exists in (ADR-0009, rule 4).

It commits when the block ends well and rolls back when it raises, and it ends inside the route,
so a commit the database refuses is an error response, never an apparent success. No external call
is made inside it: read, close, call, then open a second block to write.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.database import create_session_factory


class RollBack(Exception):  # noqa: N818 - a signal, not an error: the block ends without a commit
    """Raised inside a unit of work to end it with a rollback; the block swallows it."""


def engine_of(request: Request) -> AsyncEngine:
    """The engine the application opened at start."""
    engine: AsyncEngine = request.app.state.engine
    return engine


@asynccontextmanager
async def unit_of_work(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Open a session and its transaction; commit at the end, roll back on any exception.

    `RollBack` ends the block with a rollback and no error: an outcome the caller returned on
    purpose (a refusal that must leave nothing behind), not a failure.
    """
    async with create_session_factory(engine)() as session:
        try:
            async with session.begin():
                yield session
        except RollBack:
            return
