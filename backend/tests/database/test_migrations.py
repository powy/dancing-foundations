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

import foundation_auth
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
# The head: the right to delete an operator's password (ADR-0116). A test that adds a revision builds on it.
HEAD_REVISION = "e27b5c90d3a8"
# The head of the authentication package's series (ADR-0046): its rate-limit counters, after its
# log table, its other tables and the revision that starts the series.
PACKAGE_SERIES_HEAD = "b8d2f64c0e17"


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


# What a migration may leave behind, read from the catalogs: the objects of the `public` schema
# (tables, their columns, indexes, constraints, sequences and views as relations, types,
# functions, triggers) and the table-level rights. Extensions, other schemas, column and
# sequence rights are not compared: add a query when a revision first creates one. Alembic's
# own table is not the project's schema.
SCHEMA_QUERIES = {
    "columns": """
        SELECT table_name, column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name <> 'alembic_version'
        ORDER BY 1, 2""",
    "indexes": """
        SELECT tablename, indexname, indexdef FROM pg_indexes
        WHERE schemaname = 'public' AND tablename <> 'alembic_version' ORDER BY 1, 2""",
    "constraints": """
        SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint
        WHERE connamespace = 'public'::regnamespace
          AND conrelid::regclass::text <> 'alembic_version' ORDER BY 1, 2""",
    "privileges": """
        SELECT table_name, grantee, privilege_type FROM information_schema.table_privileges
        WHERE table_schema = 'public' AND table_name <> 'alembic_version' ORDER BY 1, 2, 3""",
    "relations": """
        SELECT relname, relkind FROM pg_class
        WHERE relnamespace = 'public'::regnamespace AND relname <> 'alembic_version'
          AND relname NOT IN (SELECT indexname FROM pg_indexes WHERE schemaname = 'public')
        ORDER BY 1""",
    "types": """
        SELECT typname, typtype FROM pg_type
        WHERE typnamespace = 'public'::regnamespace AND typrelid = 0 AND typelem = 0 ORDER BY 1""",
    "functions": """
        SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace ORDER BY 1""",
    "triggers": """
        SELECT tgrelid::regclass::text, tgname FROM pg_trigger
        WHERE NOT tgisinternal ORDER BY 1, 2""",
}


def schema_of(url: str) -> dict[str, list[tuple[object, ...]]]:
    return {name: run_query(url, query) for name, query in SCHEMA_QUERIES.items()}


def upgrade_downgrade_upgrade(configuration: Config, url: str) -> None:
    """Fail unless going back leaves the empty schema, and going forward again the first one."""
    empty = schema_of(url)

    command.upgrade(configuration, "heads")
    migrated = schema_of(url)
    command.downgrade(configuration, "base")
    assert schema_of(url) == empty, "the downgrade left something behind, or removed too much"
    command.upgrade(configuration, "heads")
    assert schema_of(url) == migrated, "the second upgrade does not give the first schema"


def test_the_series_upgrades_downgrades_and_upgrades_again(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    url = migrations_environment.owner_url

    upgrade_downgrade_upgrade(alembic_config, url)

    assert run_query(url, "SELECT name FROM project_identity") == [("dancing",)]
    assert sorted(run_query(url, "SELECT version_num FROM alembic_version")) == sorted(
        [(HEAD_REVISION,), (PACKAGE_SERIES_HEAD,)]
    )


def test_the_profiles_of_the_previous_schema_get_their_first_version(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    url = migrations_environment.owner_url
    command.upgrade(alembic_config, "auth@head")
    command.upgrade(alembic_config, "e1b7c3a95d28")
    account_id = "0190d3a0-0000-7000-8000-000000000001"
    run_query(
        url,
        "INSERT INTO accounts (id, status, email, email_verified_at)"  # noqa: S608
        f" VALUES ('{account_id}', 'active', 'ada@example.org', now())",
    )
    run_query(
        url,
        f"INSERT INTO profiles (account_id, display_name) VALUES ('{account_id}', 'Ada')",  # noqa: S608
    )

    command.upgrade(alembic_config, "heads")

    assert run_query(url, "SELECT display_name, version FROM profiles") == [("Ada", 1)]


def test_each_series_has_one_head_under_its_label(alembic_config: Config) -> None:
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(alembic_config)

    assert sorted(script.get_heads()) == sorted([HEAD_REVISION, PACKAGE_SERIES_HEAD])
    assert script.get_revision("app@head").revision == HEAD_REVISION
    assert script.get_revision("auth@head").revision == PACKAGE_SERIES_HEAD


def test_the_package_series_is_found_from_the_installed_package_not_from_a_folder(
    alembic_config: Config, backend_root: Path
) -> None:
    import foundation_auth
    from alembic.script import ScriptDirectory

    configured = alembic_config.get_version_locations_list() or []
    location = ScriptDirectory.from_config(alembic_config).get_revision("auth@head").path

    assert foundation_auth.MIGRATIONS_LOCATION in configured
    assert foundation_auth.SERIES_LABEL == "auth"
    assert Path(location).parent == Path(foundation_auth.__file__).parent / "migrations/versions"
    # No configured location reaches the package's folder through a path of the repository.
    assert not any(".." in each for each in configured)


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
    assert run_query(url, "SELECT name FROM project_identity") == [("dancing",)]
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
        source.format(first=HEAD_REVISION), encoding="utf-8"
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
    assert sorted(
        run_query(migrations_environment.owner_url, "SELECT version_num FROM alembic_version")
    ) == sorted([(HEAD_REVISION,), (PACKAGE_SERIES_HEAD,)])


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
    assert f"down_revision: str | Sequence[str] | None = '{HEAD_REVISION}'" in body.replace(
        '"', "'"
    )


@pytest.fixture
def package_tables(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[sa.Table, sa.Table]]:
    """Two tables of the authentication package, in the database and in the models.

    The test makes the package own two more tables than its own, as `foundation_auth.TABLE_NAMES`
    would say, creates them in the migrated database, and declares them in the application's
    metadata, as it would when the application loads the package's models so that its foreign
    keys to the account resolve.
    """
    names = frozenset({"auth_probe_accounts", "auth_probe_sessions"})
    monkeypatch.setattr(foundation_auth, "TABLE_NAMES", foundation_auth.TABLE_NAMES | names)
    accounts = sa.Table(
        "auth_probe_accounts", Base.metadata, sa.Column("id", sa.Integer, primary_key=True)
    )
    sessions = sa.Table(
        "auth_probe_sessions",
        Base.metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.ForeignKey("auth_probe_accounts.id"), nullable=False),
    )
    yield accounts, sessions
    Base.metadata.remove(sessions)
    Base.metadata.remove(accounts)


def create_package_tables(url: str) -> None:
    run_query(url, "CREATE TABLE auth_probe_accounts (id integer PRIMARY KEY)")
    run_query(
        url,
        "CREATE TABLE auth_probe_sessions (id integer PRIMARY KEY, "
        "account_id integer NOT NULL REFERENCES auth_probe_accounts (id))",
    )


def test_a_migrated_unchanged_database_with_the_packages_tables_autogenerates_nothing(
    migrations_environment: ClonedDatabase,
    alembic_config: Config,
    package_tables: tuple[sa.Table, sa.Table],
) -> None:
    command.upgrade(alembic_config, "heads")
    create_package_tables(migrations_environment.owner_url)

    # The tables are in the database and in the models: the filter leaves them out of both sides.
    command.check(alembic_config)


def test_a_changed_application_model_autogenerates_only_that_change_beside_the_packages_tables(
    migrations_environment: ClonedDatabase,
    copied_migrations: Path,
    package_tables: tuple[sa.Table, sa.Table],
    drift_probe_table: sa.Table,
) -> None:
    configuration = Config(str(copied_migrations / "alembic.ini"))
    command.upgrade(configuration, "heads")
    create_package_tables(migrations_environment.owner_url)
    # The queue's tables are in the database too, and in no model.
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
    # Exactly the expected operation: not nothing (a filter that excludes everything), and no
    # operation on a table of the package or of the queue, in either direction.
    assert re.findall(r"^\s+op\.(\w+)\(\s*['\"](\w+)", upgrade_body, re.MULTILINE) == [
        ("create_table", "drift_probe")
    ]
    assert "auth_probe" not in body
    assert "procrastinate" not in body


def test_without_the_filter_the_packages_tables_would_be_proposed_again(
    migrations_environment: ClonedDatabase,
    alembic_config: Config,
    package_tables: tuple[sa.Table, sa.Table],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command.upgrade(alembic_config, "heads")
    # The package does not declare its tables: what the filter prevents shows.
    monkeypatch.setattr(foundation_auth, "TABLE_NAMES", frozenset())

    with pytest.raises(CommandError, match="New upgrade operations detected"):
        command.check(alembic_config)


def test_the_upgrade_can_be_written_as_sql_for_the_linter(
    migrations_environment: ClonedDatabase, alembic_config: Config, test_server: TestServer
) -> None:
    buffer = io.StringIO()
    alembic_config.output_buffer = buffer

    command.upgrade(alembic_config, "heads", sql=True)

    script = buffer.getvalue()
    # The linter must see the timeouts every online connection sets.
    assert script.startswith("SET lock_timeout = '5s';")
    assert "SET statement_timeout = '60s';" in script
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
    assert HEAD_REVISION in generated.read_text(encoding="utf-8")
    heads = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "heads"],
        cwd=copied_migrations,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    # One head per series: the application's moved to the new revision, the package's did not.
    lines = heads.strip().splitlines()
    assert len(lines) == 2
    assert [line for line in lines if "(app)" in line] == [
        f"{generated.name.split('_')[2]} (app) (head)"
    ]
    assert f"{PACKAGE_SERIES_HEAD} (auth) (head)" in lines


LEAVES_A_TABLE_BEHIND = """
from alembic import op

revision = "leftover0001"
down_revision = "{first}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE leftover (id integer)")


def downgrade() -> None:
    pass
"""

CANNOT_GO_BACK = """
from alembic import op

revision = "irreversible1"
down_revision = "{first}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE irreversible (id integer)")


def downgrade() -> None:
    op.execute("DROP TABLE no_such_table")
"""


@pytest.mark.parametrize(
    ("source", "message"),
    [
        pytest.param(LEAVES_A_TABLE_BEHIND, "left something behind", id="downgrade-does-nothing"),
        pytest.param(CANNOT_GO_BACK, "no_such_table", id="downgrade-fails"),
    ],
)
def test_a_revision_that_cannot_be_undone_fails_the_cycle(
    migrations_environment: ClonedDatabase,
    copied_migrations: Path,
    source: str,
    message: str,
) -> None:
    add_revision(copied_migrations, source)
    configuration = Config(str(copied_migrations / "alembic.ini"))

    with pytest.raises((AssertionError, ProgrammingError), match=message):
        upgrade_downgrade_upgrade(configuration, migrations_environment.owner_url)


QUEUE_SQL = Path(__file__).resolve().parent.parent.parent / "migrations" / "app" / "queue_sql"


def test_the_queue_schema_upgrades_a_database_that_already_has_data(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, FIRST_REVISION)
    assert run_query(
        migrations_environment.owner_url, "SELECT to_regclass('procrastinate_jobs')"
    ) == [(None,)]

    command.upgrade(alembic_config, "heads")

    url = migrations_environment.owner_url
    assert run_query(url, "SELECT name FROM project_identity") == [("dancing",)]
    assert run_query(url, "SELECT count(*) FROM procrastinate_jobs") == [(0,)]


def test_the_application_role_has_the_queue_rights_and_cannot_change_its_structure(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "heads")
    url = migrations_environment.application_url

    assert run_query(url, "SELECT has_table_privilege('procrastinate_jobs', 'INSERT')") == [(True,)]
    assert run_query(url, "SELECT has_table_privilege('procrastinate_jobs', 'TRUNCATE')") == [
        (False,)
    ]
    with pytest.raises(ProgrammingError, match="must be owner"):
        run_query(url, "DROP TABLE procrastinate_jobs")


def test_the_check_ignores_the_queue_tables_and_still_sees_a_dropped_application_table(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "heads")
    command.check(alembic_config)

    run_query(migrations_environment.owner_url, "DROP TABLE project_identity")

    with pytest.raises(CommandError, match="New upgrade operations detected"):
        command.check(alembic_config)


def test_the_provider_sign_up_revisions_keep_the_rows_the_earlier_ones_hold(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    """New checks on tables that hold data (ADR-0075): old rows of every purpose survive, and the
    checks are validated at the end."""
    command.upgrade(alembic_config, "auth@b6d1e8f20a37")
    url = migrations_environment.owner_url
    run_query(
        url,
        "INSERT INTO accounts (id, status, email, email_verified_at) VALUES"
        " ('00000000-0000-4000-8000-000000000001', 'active', 'old@example.org', now())",
    )
    for number, (purpose, account) in enumerate(
        [("sign_up", None), ("password_reset", "'00000000-0000-4000-8000-000000000001'")]
    ):
        run_query(
            url,
            "INSERT INTO auth_tokens (id, purpose, token_hash, account_id, email, expires_at)"  # noqa: S608
            f" VALUES (gen_random_uuid(), '{purpose}', decode(repeat('0{number}', 32), 'hex'),"
            f" {account or 'NULL'}, 'old@example.org', now() + interval '1 day')",
        )
    run_query(
        url,
        "INSERT INTO oidc_exchanges (state_hash, purpose, nonce, code_verifier, browser_hash,"
        " created_at, expires_at) VALUES (decode(repeat('aa', 32), 'hex'), 'sign_in', 'n', 'v',"
        " decode(repeat('bb', 32), 'hex'), now(), now() + interval '10 minutes')",
    )

    command.upgrade(alembic_config, "heads")

    assert run_query(url, "SELECT count(*) FROM auth_tokens") == [(2,)]
    assert run_query(url, "SELECT count(*) FROM oidc_exchanges") == [(1,)]
    assert run_query(
        url,
        "SELECT count(*) FROM pg_constraint WHERE NOT convalidated"
        " AND conrelid IN ('auth_tokens'::regclass, 'oidc_exchanges'::regclass)",
    ) == [(0,)]


def test_the_announced_size_revisions_keep_the_files_the_earlier_ones_hold(
    migrations_environment: ClonedDatabase, alembic_config: Config
) -> None:
    """A new check on a table that holds data (ADR-0075): the old files survive with no announced
    size, and the check is validated at the end."""
    # The files refer to accounts, which are the authentication package's.
    command.upgrade(alembic_config, "auth@head")
    command.upgrade(alembic_config, "app@e1b7c3a95d28")
    url = migrations_environment.owner_url
    organization = "00000000-0000-4000-8000-000000000001"
    run_query(
        url,
        f"INSERT INTO organizations (id, name, is_personal) VALUES ('{organization}', 'Acme', false)",  # noqa: S608
    )
    for state, content in (("pending", "NULL, NULL"), ("ready", "20, 'image/png'")):
        run_query(
            url,
            "INSERT INTO files (id, organization_id, purpose, storage_key, display_name, state,"  # noqa: S608
            f" size_bytes, detected_type) SELECT id, '{organization}', 'attachment',"
            f" 'org/{organization}/' || id, 'a.png', '{state}', {content}"
            " FROM (SELECT gen_random_uuid() AS id) AS made",
        )

    command.upgrade(alembic_config, "heads")

    assert run_query(
        url, "SELECT state, size_bytes, announced_size_bytes FROM files ORDER BY state"
    ) == [("pending", None, None), ("ready", 20, None)]
    assert run_query(
        url,
        "SELECT convalidated FROM pg_constraint WHERE conname = 'ck_files_announced_size_not_negative'",
    ) == [(True,)]
