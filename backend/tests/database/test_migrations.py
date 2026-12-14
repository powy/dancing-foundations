"""Migrations: the application's series, run as the owner role (ADR-0011, ADR-0075, ADR-0081).

Each test works on its own copy of the test server's empty database, with the real roles.
"""

import io
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.util import CommandError
from database_server import ClonedDatabase, TestServer
from sqlalchemy.exc import DataError, ProgrammingError

from app.core.database import Base

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

FIRST_REVISION = "accad2b8bbbd"


@pytest.fixture
def migrations_environment(
    empty_database: ClonedDatabase, test_server: TestServer, monkeypatch: pytest.MonkeyPatch
) -> ClonedDatabase:
    """Point the settings that `migrations/env.py` reads at the test's database, as the owner."""
    monkeypatch.setenv("APP_MIGRATION_DATABASE_URL", empty_database.owner_url)
    monkeypatch.setenv("APP_DATABASE_APPLICATION_ROLE", test_server.db_app_user)
    return empty_database


@pytest.fixture
def alembic_config(backend_root: Path) -> Config:
    return Config(str(backend_root / "alembic.ini"))


def run_query(url: str, statement: str) -> list[tuple[object, ...]]:
    engine = sa.create_engine(url)
    try:
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement))
            return [tuple(row) for row in result] if result.returns_rows else []
    finally:
        engine.dispose()


@pytest.fixture
def drift_probe_table() -> Iterator[sa.Table]:
    """A table that is in a model and not in the database: the change of a developer."""
    table = sa.Table("drift_probe", Base.metadata, sa.Column("id", sa.Integer, primary_key=True))
    yield table
    Base.metadata.remove(table)


def test_the_series_upgrades_downgrades_and_upgrades_again(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    url = migrations_environment.owner_url

    command.upgrade(alembic_config, "heads")
    assert run_query(url, "SELECT name FROM project_identity") == [("snacky",)]
    assert run_query(url, "SELECT version_num FROM alembic_version") == [(FIRST_REVISION,)]

    command.downgrade(alembic_config, "base")
    assert run_query(url, "SELECT to_regclass('project_identity')") == [(None,)]

    command.upgrade(alembic_config, "heads")
    assert run_query(url, "SELECT name FROM project_identity") == [("snacky",)]


def test_the_application_series_has_one_head_under_its_label(alembic_config: Config) -> None:
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(alembic_config)

    assert script.get_heads() == [FIRST_REVISION]
    assert script.get_revision("app@head").revision == FIRST_REVISION


def test_the_application_role_reads_the_identity_and_nothing_more(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "heads")
    url = migrations_environment.application_url

    granted = {
        privilege
        for privilege in (
            "SELECT",
            "INSERT",
            "UPDATE",
            "DELETE",
            "TRUNCATE",
            "REFERENCES",
            "TRIGGER",
        )
        if run_query(url, f"SELECT has_table_privilege('project_identity', '{privilege}')")
        == [(True,)]
    }
    assert granted == {"SELECT"}
    assert run_query(url, "SELECT name FROM project_identity") == [("snacky",)]
    with pytest.raises(ProgrammingError, match="permission denied"):
        run_query(url, "CREATE TABLE intruder (id integer)")


def test_the_identity_table_holds_one_row_only(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "heads")
    url = migrations_environment.owner_url

    with pytest.raises(sa.exc.IntegrityError):
        run_query(url, "INSERT INTO project_identity (name) VALUES ('second')")
    with pytest.raises(sa.exc.IntegrityError):
        run_query(url, "INSERT INTO project_identity (singleton, name) VALUES (false, 'second')")


def test_a_migration_run_as_the_application_role_is_refused(
    migrations_environment: ClonedDatabase,
    alembic_config: Config,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_MIGRATION_DATABASE_URL", migrations_environment.application_url)

    with pytest.raises(ProgrammingError, match="permission denied"):
        command.upgrade(alembic_config, "heads")

    assert run_query(
        migrations_environment.owner_url, "SELECT to_regclass('project_identity')"
    ) == [(None,)]


def test_a_migration_without_a_url_says_what_is_missing(
    alembic_config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("APP_MIGRATION_DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="APP_MIGRATION_DATABASE_URL"):
        command.upgrade(alembic_config, "heads")


PROBE_REVISION = """
from alembic import op

revision = "probe0000001"
down_revision = "{first}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE probe AS SELECT current_setting('lock_timeout') AS lock_timeout, "
        "current_setting('statement_timeout') AS statement_timeout, "
        "current_setting('TimeZone') AS time_zone"
    )


def downgrade() -> None:
    op.execute("DROP TABLE probe")
"""

FAILING_REVISION = """
from alembic import op

revision = "failing00001"
down_revision = "{first}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SELECT 1 / 0")


def downgrade() -> None:
    pass
"""


@pytest.fixture
def copied_migrations(backend_root: Path, tmp_path: Path) -> Path:
    """A copy of `alembic.ini` and the migrations, where a test may add a revision."""
    copy = tmp_path / "backend"
    copy.mkdir()
    shutil.copy(backend_root / "alembic.ini", copy)
    shutil.copytree(
        backend_root / "migrations",
        copy / "migrations",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    return copy


def add_revision(copy: Path, source: str) -> None:
    versions = copy / "migrations" / "app" / "versions"
    (versions / "20261213_added_by_the_test.py").write_text(
        source.format(first=FIRST_REVISION), encoding="utf-8"
    )


def test_every_connection_of_a_migration_has_its_timeouts_and_reads_utc(
    migrations_environment: ClonedDatabase, copied_migrations: Path
) -> None:
    add_revision(copied_migrations, PROBE_REVISION)

    command.upgrade(Config(str(copied_migrations / "alembic.ini")), "heads")

    assert run_query(
        migrations_environment.owner_url,
        "SELECT lock_timeout, statement_timeout, time_zone FROM probe",
    ) == [("5s", "1min", "UTC")]


def test_each_revision_commits_on_its_own(
    migrations_environment: ClonedDatabase, copied_migrations: Path
) -> None:
    add_revision(copied_migrations, FAILING_REVISION)

    with pytest.raises(DataError, match="division by zero"):
        command.upgrade(Config(str(copied_migrations / "alembic.ini")), "heads")

    # The first revision stays applied; with one transaction for the whole run, nothing would.
    assert run_query(
        migrations_environment.owner_url, "SELECT version_num FROM alembic_version"
    ) == [(FIRST_REVISION,)]


def test_an_unchanged_database_autogenerates_nothing(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "heads")

    command.check(alembic_config)


def test_a_drifted_model_fails_the_check(
    migrations_environment: ClonedDatabase, alembic_config: Config, drift_probe_table: sa.Table
) -> None:
    command.upgrade(alembic_config, "heads")

    with pytest.raises(CommandError, match="New upgrade operations detected"):
        command.check(alembic_config)


def test_a_changed_model_autogenerates_exactly_that_change(
    migrations_environment: ClonedDatabase,
    copied_migrations: Path,
    drift_probe_table: sa.Table,
) -> None:
    configuration = Config(str(copied_migrations / "alembic.ini"))
    command.upgrade(configuration, "heads")
    versions = copied_migrations / "migrations" / "app" / "versions"
    before = set(versions.glob("*.py"))

    command.revision(
        configuration,
        message="add the drift probe",
        autogenerate=True,
        head="app@head",
        version_path=str(versions),
    )

    (generated,) = set(versions.glob("*.py")) - before
    body = generated.read_text(encoding="utf-8")
    upgrade_body = body.split("def upgrade()")[1].split("def downgrade()")[0]
    assert re.findall(r"^\s+op\.(\w+)\(\s*['\"](\w+)", upgrade_body, re.MULTILINE) == [
        ("create_table", "drift_probe")
    ]
    assert f"down_revision: str | Sequence[str] | None = '{FIRST_REVISION}'" in body.replace(
        '"', "'"
    )


def test_the_upgrade_can_be_written_as_sql_for_the_linter(
    migrations_environment: ClonedDatabase, alembic_config: Config, test_server: TestServer
) -> None:
    buffer = io.StringIO()
    alembic_config.output_buffer = buffer

    command.upgrade(alembic_config, "heads", sql=True)

    script = buffer.getvalue()
    assert "CREATE TABLE project_identity" in script
    assert f"GRANT SELECT ON project_identity TO {test_server.db_app_user}" in script


def test_the_revision_task_writes_into_the_application_series_under_its_label(
    migrations_environment: ClonedDatabase, copied_migrations: Path, repository_root: Path
) -> None:
    task = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"][
        "db:revision"
    ]["run"]
    arguments = task.removeprefix("uv run --locked --directory backend alembic ").split()
    assert arguments != task.split(), "the task no longer runs Alembic from backend/"
    command.upgrade(Config(str(copied_migrations / "alembic.ini")), "heads")
    versions = copied_migrations / "migrations" / "app" / "versions"
    before = set(versions.glob("*.py"))

    subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *arguments, "-m", "a change"],
        cwd=copied_migrations,
        check=True,
        capture_output=True,
    )

    (generated,) = set(versions.glob("*.py")) - before
    assert FIRST_REVISION in generated.read_text(encoding="utf-8")
    heads = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "heads"],
        cwd=copied_migrations,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert len(heads.strip().splitlines()) == 1
    assert "(app)" in heads
