"""One database per test, cloned from a per-worker template (ADR-0031)."""

import shutil
import threading
from collections.abc import Iterator
from pathlib import Path

import database_clones
import psycopg
import pytest
from alembic.config import Config
from database_clones import (
    DatabaseRefusedError,
    WorkerTemplates,
    administrator,
    clone_database,
    drop_database,
    ensure_migrated_template,
)
from database_server import ClonedDatabase, TestServer, render_url
from psycopg import sql

from app.core.identifiers import new_random_identifier

pytestmark = [pytest.mark.database, pytest.mark.real_commit]


def database_exists(server: TestServer, name: str) -> bool:
    with administrator(server) as connection:
        row = connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone()
    return row is not None


def unique_name(prefix: str) -> str:
    """A name of the helper's shape that no earlier, aborted run can have left behind."""
    return f"{prefix}{new_random_identifier().hex[:12]}"


def connect(url: str) -> psycopg.Connection[tuple[object, ...]]:
    return psycopg.connect(url.replace("postgresql+psycopg", "postgresql"), autocommit=True)


@pytest.fixture
def other_workers(test_server: TestServer, backend_root: Path) -> Iterator[list[WorkerTemplates]]:
    """Two more workers, as if `pytest -n 2` ran inside this test."""
    configuration = Config(str(backend_root / "alembic.ini"))
    workers = [WorkerTemplates(test_server, name, configuration) for name in ("gw90", "gw91")]
    yield workers
    for worker in workers:
        worker.close()


def test_a_commit_made_in_a_test_is_visible_from_a_second_connection(
    cloned_database: ClonedDatabase,
) -> None:
    with connect(cloned_database.owner_url) as writer:
        writer.execute("CREATE TABLE committed (id integer)")
        writer.execute("INSERT INTO committed VALUES (1)")

    with connect(cloned_database.owner_url) as second:
        assert second.execute("SELECT id FROM committed").fetchall() == [(1,)]


def test_a_clone_is_migrated_and_owned_as_in_production(
    cloned_database: ClonedDatabase, test_server: TestServer
) -> None:
    with connect(cloned_database.application_url) as connection:
        assert connection.execute("SELECT name FROM project_identity").fetchall() == [("dancing",)]
    with connect(cloned_database.owner_url) as connection:
        owner = connection.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()"
        ).fetchone()
    assert owner == (test_server.db_owner_user,)


def test_a_clone_succeeds_while_a_session_is_held_open_on_its_template(
    test_server: TestServer, other_workers: list[WorkerTemplates]
) -> None:
    template = other_workers[0].migrated_template()
    owner_url = render_url(
        test_server, test_server.db_owner_user, test_server.db_owner_password, template
    )
    with administrator(test_server) as connection, connect(owner_url) as session:
        session.execute("SELECT 1")

        clone = clone_database(connection, test_server, template, unique_name("test_clone_"))
        try:
            assert database_exists(test_server, clone.name)
        finally:
            drop_database(connection, clone.name)

        # The helper ended the session instead of waiting for it, or failing.
        with pytest.raises(psycopg.OperationalError):
            session.execute("SELECT 1")


def test_two_workers_never_see_each_others_rows(
    test_server: TestServer, other_workers: list[WorkerTemplates]
) -> None:
    first, second = other_workers
    assert first.migrated_template() != second.migrated_template()

    with administrator(test_server) as connection:
        written = clone_database(
            connection, test_server, first.migrated_template(), unique_name("test_clone_")
        )
        databases = [written]
        try:
            with connect(written.owner_url) as session:
                session.execute("CREATE TABLE left_by_a_test (id integer)")
                session.execute("INSERT INTO left_by_a_test VALUES (1)")
            # Neither the next test of the same worker nor another worker finds what it left.
            later_in_first = clone_database(
                connection, test_server, first.migrated_template(), unique_name("test_clone_")
            )
            databases.append(later_in_first)
            in_second = clone_database(
                connection, test_server, second.migrated_template(), unique_name("test_clone_")
            )
            databases.append(in_second)
            for other in (later_in_first, in_second):
                with connect(other.owner_url) as session:
                    assert session.execute("SELECT to_regclass('left_by_a_test')").fetchall() == [
                        (None,)
                    ]
        finally:
            for database in databases:
                drop_database(connection, database.name)


def test_a_database_is_dropped_although_the_application_role_left_a_session_open(
    test_server: TestServer, other_workers: list[WorkerTemplates]
) -> None:
    template = other_workers[0].migrated_template()
    with administrator(test_server) as connection:
        clone = clone_database(connection, test_server, template, unique_name("test_clone_"))
        # The administrator may not end the application role's sessions: a test that leaks one
        # must still find its database dropped.
        with connect(clone.application_url) as leaked:
            leaked.execute("SELECT 1")
            threading.Timer(1.0, leaked.close).start()

            drop_database(connection, clone.name)

        assert not database_exists(test_server, clone.name)


def test_the_migrated_template_is_built_once_and_kept(
    test_server: TestServer, backend_root: Path
) -> None:
    configuration = Config(str(backend_root / "alembic.ini"))
    with administrator(test_server) as connection:
        first = ensure_migrated_template(connection, test_server, configuration)
        second = ensure_migrated_template(connection, test_server, configuration)

    assert second.name == first.name
    assert second.built is False


def test_changing_a_migration_builds_a_new_template_and_keeps_the_old_one(
    test_server: TestServer, backend_root: Path, tmp_path: Path
) -> None:
    copy = tmp_path / "backend"
    copy.mkdir()
    shutil.copy(backend_root / "alembic.ini", copy)
    shutil.copytree(
        backend_root / "migrations",
        copy / "migrations",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    configuration = Config(str(copy / "alembic.ini"))
    environment = copy / "migrations" / "env.py"

    def change_the_environment() -> None:
        # A change no earlier run made: the templates it gives are this test's own, and the
        # cached one the other tests clone from is left alone.
        environment.write_text(
            environment.read_text(encoding="utf-8") + f"\n# {new_random_identifier()}\n"
        )

    change_the_environment()
    with administrator(test_server) as connection:
        before = ensure_migrated_template(connection, test_server, configuration)
        try:
            change_the_environment()
            after = ensure_migrated_template(connection, test_server, configuration)
            try:
                assert before.built is True
                assert after.name != before.name
                assert after.built is True
                assert database_exists(test_server, after.name)
                # Another checkout may still be using the old one.
                assert database_exists(test_server, before.name)
            finally:
                drop_database(connection, after.name)
        finally:
            drop_database(connection, before.name)


def test_the_helper_refuses_to_drop_a_database_it_did_not_create(test_server: TestServer) -> None:
    foreign = unique_name("test_clone_made_by_someone_else_")
    with administrator(test_server) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(foreign)))
        try:
            with pytest.raises(DatabaseRefusedError, match="did not create"):
                drop_database(connection, foreign)
            assert database_exists(test_server, foreign)
        finally:
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(foreign))
            )


def test_the_helper_checks_the_server_that_answered(
    test_server: TestServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        database_clones, "refusal_for_live_server", lambda **_: "it keeps its data safe"
    )

    with (
        pytest.raises(DatabaseRefusedError, match="keeps its data safe"),
        administrator(test_server),
    ):
        pytest.fail("the helper used a server that is not the test server")


def test_the_helper_refuses_to_drop_the_template_database_of_the_server(
    test_server: TestServer,
) -> None:
    with administrator(test_server) as connection, pytest.raises(DatabaseRefusedError):
        drop_database(connection, test_server.postgres_test_db)

    assert database_exists(test_server, test_server.postgres_test_db)
