"""The SQL of a new migration is read by Squawk (ADR-0075); each rule it enforces has a fault."""

import shutil
import subprocess
from pathlib import Path

import pytest

from repo_checks.migration_lint import (
    Revision,
    alembic_range,
    merge_has_operations,
    parse_revision,
    revision_files,
    runs_frozen_sql,
    squawk_command,
    without_bookkeeping,
)

REVISION_SOURCE = '''"""add items"""

from collections.abc import Sequence

revision: str = "b2c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "accad2b8bbbd"
branch_labels = None
depends_on = None
'''


def test_the_identifiers_are_read_from_the_source_of_a_revision() -> None:
    assert parse_revision(REVISION_SOURCE) == Revision("b2c3d4e5f6a7", ("accad2b8bbbd",))


def test_the_first_revision_has_no_parent() -> None:
    source = 'revision = "accad2b8bbbd"\ndown_revision = None\n'

    assert parse_revision(source) == Revision("accad2b8bbbd", ())


def test_a_merge_has_several_parents() -> None:
    source = 'revision = "c"\ndown_revision = ("a", "b")\n'

    assert parse_revision(source) == Revision("c", ("a", "b"))


def test_a_revision_without_an_identifier_is_refused() -> None:
    with pytest.raises(ValueError, match="no `revision`"):
        parse_revision("down_revision = None\n")


@pytest.mark.parametrize(
    ("revision", "expected"),
    [
        (Revision("a", ()), "base:a"),
        (Revision("b", ("a",)), "a:b"),
        (Revision("c", ("a", "b")), None),
    ],
)
def test_the_range_of_a_revision_starts_at_its_parent(
    revision: Revision, expected: str | None
) -> None:
    assert alembic_range(revision) == expected


def test_only_the_revision_files_of_a_series_are_linted() -> None:
    changed = [
        "backend/migrations/app/versions/20261213_0900_b2c3_add_items.py",
        "backend/migrations/env.py",
        "backend/migrations/app/versions/__pycache__/x.pyc",
        "backend/src/app/versions/x.py",
        "packages/auth/migrations/auth/versions/y.py",
        "packages/auth/src/foundation_auth/migrations/versions/20261215_1700_c3a9_start.py",
        "packages/auth/src/foundation_auth/migrations/versions/__pycache__/x.pyc",
        "packages/auth/src/foundation_auth/__init__.py",
        "packages/auth/tests/migrations/versions/z.py",
    ]

    # The application's series, and a package's inside the package (ADR-0011).
    assert revision_files(changed) == [
        "backend/migrations/app/versions/20261213_0900_b2c3_add_items.py",
        "packages/auth/src/foundation_auth/migrations/versions/20261215_1700_c3a9_start.py",
    ]


def test_alembic_own_table_is_not_linted() -> None:
    sql = (
        "BEGIN;\n\nCREATE TABLE alembic_version (\n    version_num VARCHAR(32) NOT NULL, \n"
        "    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)\n);\n\n"
        "-- Running upgrade  -> a\n\nCREATE TABLE t (id integer);\n\nCOMMIT;\n"
    )

    linted = without_bookkeeping(sql)

    assert "alembic_version" not in linted
    assert "CREATE TABLE t (id integer);" in linted


# What Alembic writes for one revision: the two timeouts, then its own transaction.
TIMEOUTS = "SET lock_timeout = '5s';\n\nSET statement_timeout = '60s';\n\n"


def squawk(repository_root: Path, sql: str) -> subprocess.CompletedProcess[str]:
    program = shutil.which("squawk")
    assert program is not None, "squawk is not installed: `mise install` pins it"
    command = squawk_command(repository_root / ".squawk.toml", "revision.py")
    return subprocess.run(  # noqa: S603
        [program, *command[1:]], input=sql, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize(
    ("statement", "rule"),
    [
        pytest.param(
            "CREATE INDEX ix_items_name ON items (name);",
            "require-concurrent-index-creation",
            id="index without CONCURRENTLY",
        ),
        pytest.param(
            "ALTER TABLE items ADD CONSTRAINT fk FOREIGN KEY (a) REFERENCES t (id);",
            "constraint-missing-not-valid",
            id="constraint validated at once",
        ),
        pytest.param(
            "ALTER TABLE items RENAME COLUMN title TO name;",
            "renaming-column",
            id="direct rename",
        ),
    ],
)
def test_a_risky_operation_on_an_existing_table_is_refused(
    repository_root: Path, statement: str, rule: str
) -> None:
    outcome = squawk(repository_root, f"{TIMEOUTS}BEGIN;\n\n{statement}\n\nCOMMIT;\n")

    assert outcome.returncode == 1
    assert rule in outcome.stdout + outcome.stderr


def test_a_justified_exception_is_written_in_the_revision(repository_root: Path) -> None:
    sql = (
        f"{TIMEOUTS}BEGIN;\n\n-- squawk-ignore require-concurrent-index-creation\n"
        "CREATE INDEX IF NOT EXISTS ix_items_name ON items (name);\n\nCOMMIT;\n"
    )

    assert squawk(repository_root, sql).returncode == 0


def test_a_safe_revision_passes(repository_root: Path) -> None:
    sql = (
        f"{TIMEOUTS}BEGIN;\n\nCREATE TABLE items (id uuid NOT NULL, name text NOT NULL, "
        "CONSTRAINT pk_items PRIMARY KEY (id));\n\nCOMMIT;\n"
    )

    assert squawk(repository_root, sql).returncode == 0


def test_a_merge_that_only_joins_the_heads_has_no_operation() -> None:
    source = 'def upgrade() -> None:\n    """Join."""\n    pass\n\n\ndef downgrade() -> None:\n    pass\n'

    assert not merge_has_operations(source)


def test_a_merge_that_changes_the_schema_is_not_waved_through() -> None:
    source = 'def upgrade() -> None:\n    op.execute("CREATE INDEX i ON t (a)")\n'

    assert merge_has_operations(source)


def test_a_parent_that_is_not_a_literal_is_refused_rather_than_read_as_none() -> None:
    source = 'revision = "b"\ndown_revision = previous_revision()\n'

    with pytest.raises(ValueError, match="not a literal"):
        parse_revision(source)


def test_a_revision_that_freezes_a_library_file_is_out_of_scope() -> None:
    assert runs_frozen_sql('FROZEN_SQL = "queue_sql/schema.sql"\n')
    assert runs_frozen_sql('FROZEN_SQL: str = "queue_sql/schema.sql"\n')


def test_an_ordinary_revision_stays_in_scope() -> None:
    assert not runs_frozen_sql(REVISION_SOURCE)
    assert not runs_frozen_sql('NOT_FROZEN_SQL = "x"\nother = FROZEN_SQL\n')
