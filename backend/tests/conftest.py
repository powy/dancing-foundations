import time
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from database_server import ClonedDatabase, TestServer, render_url
from fastapi.testclient import TestClient
from psycopg import sql

from app.core.config import Environment, Settings
from app.core.identifiers import new_random_identifier
from app.main import create_app


@pytest.fixture
def backend_root() -> Path:
    return Path(__file__).resolve().parent.parent


@pytest.fixture
def repository_root(backend_root: Path) -> Path:
    return backend_root.parent


@pytest.fixture
def test_settings() -> Settings:
    return Settings(environment=Environment.TEST)


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings)) as test_client:
        yield test_client


DROP_ATTEMPTS = 10
DROP_PAUSE_SECONDS = 0.2
DATABASE_VARIABLES = (
    "APP_DATABASE_URL",
    "APP_MIGRATION_DATABASE_URL",
    "APP_DATABASE_APPLICATION_ROLE",
)


@pytest.fixture(autouse=True)
def no_development_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test never reaches the development database through the variables `mise` sets.

    A test that needs a database asks for `cloned_database` and sets these itself.
    """
    for name in DATABASE_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def drop_database(administrator_connection: psycopg.Connection[object], name: str) -> None:
    """Drop a test's database, waiting for the sessions the test just closed to end.

    A session closed by the test may still be ending on the server. `FORCE` would end it, but
    the administrator may only end the owner role's sessions, not the application role's, so
    the drop is tried again a few times instead.
    """
    statement = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
    for _ in range(DROP_ATTEMPTS - 1):
        try:
            administrator_connection.execute(statement)
        except psycopg.errors.InsufficientPrivilege, psycopg.errors.ObjectInUse:
            time.sleep(DROP_PAUSE_SECONDS)
        else:
            return
    administrator_connection.execute(statement)


@pytest.fixture(scope="session")
def test_server() -> TestServer:
    return TestServer()


@pytest.fixture
def cloned_database(test_server: TestServer) -> Iterator[ClonedDatabase]:
    """A copy of the test server's template, never migrated; it is dropped afterwards.

    The test-only administrator role creates it and the owner role owns it, so a migration
    runs as in production. Never `autouse`: a test that needs one carries the `database`
    marker, which `mise run test` selects and `mise run test:unit` does not. The rights on
    the database itself are not copied from the template, so they are set as the
    initialization script sets them.
    """
    name = f"test_{new_random_identifier().hex}"

    with psycopg.connect(
        host="127.0.0.1",
        port=test_server.postgres_test_port,
        user=test_server.db_test_admin_user,
        password=test_server.db_test_admin_password,
        dbname=test_server.postgres_test_db,
        autocommit=True,
    ) as administrator_connection:
        administrator_connection.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {} OWNER {}").format(
                sql.Identifier(name),
                sql.Identifier(test_server.postgres_test_db),
                sql.Identifier(test_server.db_owner_user),
            )
        )
        administrator_connection.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name))
        )
        administrator_connection.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(
                sql.Identifier(name),
                sql.Identifier(test_server.db_owner_user),
                sql.Identifier(test_server.db_app_user),
            )
        )
        try:
            yield ClonedDatabase(
                name=name,
                owner_url=render_url(
                    test_server, test_server.db_owner_user, test_server.db_owner_password, name
                ),
                application_url=render_url(
                    test_server, test_server.db_app_user, test_server.db_app_password, name
                ),
            )
        finally:
            drop_database(administrator_connection, name)
