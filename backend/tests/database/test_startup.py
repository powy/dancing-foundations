"""The start-up checks and `/readyz` against a real server (ADR-0080).

Each test starts the application, lifespan included, on its own database as the application
role, after changing the database the way a mistake or a deployment would.
"""

import logging

import pytest
import sqlalchemy as sa
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.core.database import create_database_engine
from app.core.startup import StartupRefusedError
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

# Nothing listens here: a connection is refused at once, as with a stopped database.
UNREACHABLE_URL = "postgresql+psycopg://app_user:unused@127.0.0.1:1/app"


def settings_for(url: str) -> Settings:
    return Settings(environment=Environment.TEST, database_url=SecretStr(url))


def change(database: ClonedDatabase, statement: str) -> None:
    engine = sa.create_engine(database.owner_url)
    try:
        with engine.begin() as connection:
            connection.execute(sa.text(statement))
    finally:
        engine.dispose()


def test_a_database_at_the_code_revision_starts_and_is_ready(
    cloned_database: ClonedDatabase,
) -> None:
    with TestClient(create_app(settings_for(cloned_database.application_url))) as client:
        assert client.get("/healthz").status_code == 200
        response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_a_database_ahead_of_the_code_starts_and_the_warning_names_the_revision(
    cloned_database: ClonedDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    change(
        cloned_database,
        "UPDATE alembic_version SET version_num = 'from_a_later_release' "
        "WHERE version_num = 'a4c8e1f6b039'",
    )

    with caplog.at_level(logging.WARNING, logger="app.core.startup"):
        with TestClient(create_app(settings_for(cloned_database.application_url))) as client:
            assert client.get("/readyz").status_code == 200

    assert "from_a_later_release" in caplog.text


def test_a_database_behind_the_code_refuses_to_start(cloned_database: ClonedDatabase) -> None:
    change(cloned_database, "DELETE FROM alembic_version")

    with pytest.raises(StartupRefusedError, match="behind the code"):
        with TestClient(create_app(settings_for(cloned_database.application_url))):
            pass


def test_a_database_with_only_the_package_series_behind_refuses_to_start(
    cloned_database: ClonedDatabase,
) -> None:
    change(cloned_database, "DELETE FROM alembic_version WHERE version_num = 'b6d1e8f20a37'")

    with pytest.raises(StartupRefusedError, match="behind the code for the series 'auth'"):
        with TestClient(create_app(settings_for(cloned_database.application_url))):
            pass


def test_a_database_with_only_the_application_series_behind_refuses_to_start(
    cloned_database: ClonedDatabase,
) -> None:
    # Whatever the application's head is: the package's series keeps its row.
    change(cloned_database, "DELETE FROM alembic_version WHERE version_num <> 'b6d1e8f20a37'")

    with pytest.raises(StartupRefusedError, match="behind the code for the series 'app'"):
        with TestClient(create_app(settings_for(cloned_database.application_url))):
            pass


def test_a_database_that_was_never_migrated_refuses_to_start(
    empty_database: ClonedDatabase,
) -> None:
    with pytest.raises(StartupRefusedError, match="no project identity"):
        with TestClient(create_app(settings_for(empty_database.application_url))):
            pass


def test_another_projects_database_refuses_to_start_even_when_it_looks_ahead(
    cloned_database: ClonedDatabase,
) -> None:
    change(
        cloned_database,
        "UPDATE alembic_version SET version_num = 'from_the_other_project' "
        "WHERE version_num = 'a4c8e1f6b039'",
    )
    change(cloned_database, "UPDATE project_identity SET name = 'other-project'")

    with pytest.raises(StartupRefusedError, match="'other-project'"):
        with TestClient(create_app(settings_for(cloned_database.application_url))):
            pass


def test_a_database_that_holds_the_next_name_of_the_project_starts(
    cloned_database: ClonedDatabase,
) -> None:
    # The renaming takes two pull requests: the next one writes this name in the first
    # migration, and the code already on `main` must run on that schema (ADR-0075).
    change(cloned_database, "UPDATE project_identity SET name = 'dancing'")

    with TestClient(create_app(settings_for(cloned_database.application_url))) as client:
        assert client.get("/readyz").status_code == 200


def test_a_database_with_no_identity_row_refuses_to_start(
    cloned_database: ClonedDatabase,
) -> None:
    change(cloned_database, "DELETE FROM project_identity")

    with pytest.raises(StartupRefusedError, match="no project identity"):
        with TestClient(create_app(settings_for(cloned_database.application_url))):
            pass


def test_the_application_role_can_read_the_version_table_and_the_identity_but_not_write(
    cloned_database: ClonedDatabase,
) -> None:
    engine = sa.create_engine(cloned_database.application_url)
    try:
        with engine.connect() as connection:
            assert connection.execute(sa.text("SELECT count(*) FROM alembic_version")).scalar() == 2
        with pytest.raises(sa.exc.ProgrammingError, match="permission denied"):
            with engine.begin() as connection:
                connection.execute(sa.text("DELETE FROM alembic_version"))
    finally:
        engine.dispose()


def test_readyz_fails_while_healthz_stays_up_when_the_database_does_not_answer() -> None:
    application = create_app(settings_for(UNREACHABLE_URL))
    # The lifespan would refuse to start on this database, so it is not run: the process is
    # simulated as one that started and then lost it.
    application.state.engine = create_database_engine(application.state.settings)
    client = TestClient(application)

    assert client.get("/healthz").status_code == 200
    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_readyz_fails_once_the_process_is_shutting_down(cloned_database: ClonedDatabase) -> None:
    application = create_app(settings_for(cloned_database.application_url))

    with TestClient(application) as client:
        assert client.get("/readyz").status_code == 200
        application.state.shutdown_flag.begin()
        response = client.get("/readyz")
        assert client.get("/healthz").status_code == 200

    assert response.status_code == 503
