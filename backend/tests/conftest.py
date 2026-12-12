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


# A database for a test that asks for one: a copy of the test server's template (ADR-0031,
# ADR-0032), created by the test-only administrator role and owned by the owner role, so a
# migration runs as in production. Never `autouse`: the tests that need it carry the
# `database` marker, which `mise run test` selects and `mise run test:unit` does not.


@pytest.fixture(scope="session")
def test_server() -> TestServer:
    return TestServer()


@pytest.fixture
def cloned_database(test_server: TestServer) -> Iterator[ClonedDatabase]:
    """An empty, never-migrated database with the roles' rights; it is dropped afterwards."""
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
            administrator_connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )
