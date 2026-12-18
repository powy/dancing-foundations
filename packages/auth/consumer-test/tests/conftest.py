"""The consumer's test database: a database of the test server, migrated by `upgrade heads`.

The server and its roles are those of `services:test` (ADR-0032, ADR-0081). The values default to
`.env.example`'s, which belong to a disposable service; a variable of the environment wins.
"""

import os
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from consumer_app.app import Settings, create_app
from consumer_app.extension import Extension
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from psycopg import sql
from sqlalchemy.engine import URL


@dataclass(frozen=True)
class Server:
    host: str
    port: int
    admin: tuple[str, str]
    owner: tuple[str, str]
    application: tuple[str, str]

    def url(self, role: tuple[str, str], database: str, driver: str = "postgresql+psycopg") -> str:
        return URL.create(
            driver,
            username=role[0],
            password=role[1],
            host=self.host,
            port=self.port,
            database=database,
        ).render_as_string(hide_password=False)


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)  # noqa: TID251 - test settings


@pytest.fixture(scope="session")
def server() -> Server:
    return Server(
        host="127.0.0.1",
        port=int(_env("POSTGRES_TEST_PORT", "5433")),
        admin=(
            _env("DB_TEST_ADMIN_USER", "app_test_admin"),
            _env("DB_TEST_ADMIN_PASSWORD", "app-test-admin-password"),
        ),
        owner=(_env("DB_OWNER_USER", "app_owner"), _env("DB_OWNER_PASSWORD", "app-owner-password")),
        application=(
            _env("DB_APP_USER", "app_user"),
            _env("DB_APP_PASSWORD", "app-user-password"),
        ),
    )


@dataclass(frozen=True)
class Database:
    name: str
    owner_url: str
    application_url: str


def migration_config(database: Database | None = None, application_role: str = "") -> Config:
    """The configuration of both series, the consumer's and the package's, as resources."""
    configuration = Config()
    configuration.set_main_option("script_location", "consumer_app:migrations")
    # The consumer's series, then the package's, named as resources of installed packages.
    configuration.set_main_option(
        "version_locations", "consumer_app:migrations/versions;foundation_auth:migrations/versions"
    )
    configuration.set_main_option("path_separator", ";")
    if database is not None:
        configuration.attributes["owner_url"] = database.owner_url
        configuration.attributes["application_role"] = application_role
    return configuration


def migrate(database: Database, application_role: str, target: str = "heads") -> None:
    """Run both series as the owner role."""
    command.upgrade(migration_config(database, application_role), target)


@pytest.fixture(scope="session")
def database(server: Server) -> Iterator[Database]:
    """A database of its own on the test server, empty, then migrated; dropped at the end."""
    name = f"consumer_{uuid.uuid7().hex[-12:]}"
    owner_name = server.owner[0]
    with psycopg.connect(
        server.url(server.admin, "postgres", "postgresql"), autocommit=True
    ) as admin:
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(name), sql.Identifier(owner_name)
            )
        )
    created = Database(
        name=name,
        owner_url=server.url(server.owner, name),
        application_url=server.url(server.application, name),
    )
    try:
        with psycopg.connect(
            server.url(server.owner, name, "postgresql"), autocommit=True
        ) as owner:
            owner.execute(sql.SQL("REVOKE ALL ON SCHEMA public FROM PUBLIC"))
            owner.execute(
                sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
                    sql.Identifier(server.application[0])
                )
            )
        migrate(created, server.application[0])
        yield created
    finally:
        with psycopg.connect(
            server.url(server.admin, "postgres", "postgresql"), autocommit=True
        ) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture
def owner(database: Database) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    """A connection of the owner role, to read what the application role may not."""
    url = database.owner_url.replace("postgresql+psycopg", "postgresql")
    with psycopg.connect(url, autocommit=True) as connection:
        yield connection


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass(frozen=True)
class Running:
    app: FastAPI
    client: AsyncClient


async def _run(database: Database, extension: Extension | None) -> AsyncIterator[Running]:
    settings = Settings(database_url=database.application_url)
    app = create_app(settings) if extension is None else create_app(settings, extension)
    # An application failure reaches the test as the exception it is, not as a 500.
    transport = ASGITransport(app=app, raise_app_exceptions=True)
    async with AsyncClient(transport=transport, base_url="http://consumer") as client:
        yield Running(app=app, client=client)
    await app.state.engine.dispose()
    app.state.hashing.shutdown()


@pytest.fixture
async def running(database: Database) -> AsyncIterator[Running]:
    async for value in _run(database, None):
        yield value


@pytest.fixture
async def failing(database: Database) -> AsyncIterator[Running]:
    from consumer_app.extension import failing_extension  # noqa: PLC0415

    async for value in _run(database, failing_extension):
        yield value
