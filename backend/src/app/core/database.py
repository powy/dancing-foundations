"""The database engine and the session factory (ADR-0009, ADR-0010).

Nothing here opens a connection: an engine connects when first used, so importing the
application needs no database (ADR-0029). Transactions open only inside a unit of work,
which a later slice adds on top of `create_session_factory`.
"""

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings

# Every connection of the application tells PostgreSQL to read and write instants in UTC
# (ADR-0063): the server's own setting is never relied on.
UTC_CONNECTION_OPTIONS = "-c timezone=UTC"

# The one naming convention of constraints and indexes (CTR-R16, ADR-0121 rule 4, written in
# docs/conventions.md): every name is built from the table and all the columns it covers, so two
# constraints on the same table never collide and no tool invents a name. Every backend writes
# the same names, and an error is translated by the constraint's name. A check constraint is
# named by hand (`ck_<table>_<what it requires>`); a name longer than PostgreSQL's limit is
# refused by the naming test instead of cut.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """The parent of every model; `Base.metadata` is what migrations compare to the database."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class DatabaseNotConfiguredError(Exception):
    """Raised at start when a process that needs the database has no URL for it."""


def create_database_engine(settings: Settings) -> AsyncEngine:
    """Return the engine of the application role, with the pool settings of `settings`."""
    if settings.database_url is None:
        raise DatabaseNotConfiguredError("APP_DATABASE_URL is not set")
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        pool_timeout=settings.database_pool_timeout_seconds,
        pool_recycle=settings.database_pool_recycle_seconds,
        # A connection that died while idle is replaced before use, not at the first query.
        pool_pre_ping=True,
        # An error text names the statement; it must not carry the values bound to it (ADR-0050).
        hide_parameters=True,
        connect_args={"options": UTC_CONNECTION_OPTIONS},
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Return the session factory; `expire_on_commit=False` avoids implicit reloads (ADR-0009)."""
    return async_sessionmaker(engine, expire_on_commit=False)
