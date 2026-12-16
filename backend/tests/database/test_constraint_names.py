"""Every constraint and index of the migrated database follows the naming convention (CTR-R16).

The objects private to the backend (Alembic's bookkeeping, Procrastinate's schema) are named by
their own tools: `contract/schema-exclusions/fastapi.txt` lists them, and they are left out.
"""

from pathlib import Path

import pytest
import sqlalchemy as sa
from database_server import ClonedDatabase
from naming_rules import NamedObject, violations

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

EXCLUSIONS_FILE = Path(__file__).resolve().parents[3] / "contract/schema-exclusions/fastapi.txt"

# `contype`: p, u, f and c are the constraints the convention names. `n` (not null, new in
# PostgreSQL 18) and `t` (a constraint trigger) carry no name a project chooses.
CONSTRAINTS = """
    SELECT c.contype, c.conname, t.relname,
           ARRAY(SELECT a.attname FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, position)
                 JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
                 ORDER BY k.position),
           r.relname
    FROM pg_constraint c
    JOIN pg_class t ON t.oid = c.conrelid
    LEFT JOIN pg_class r ON r.oid = c.confrelid
    WHERE t.relnamespace = 'public'::regnamespace AND c.contype IN ('p', 'u', 'f', 'c')
"""
# An index that backs a constraint carries the constraint's name: it is checked as a constraint.
INDEXES = """
    SELECT i.relname, t.relname, x.indisunique,
           x.indexprs IS NULL AND x.indpred IS NULL AS on_plain_columns,
           ARRAY(SELECT a.attname FROM unnest(x.indkey) WITH ORDINALITY AS k(attnum, position)
                 JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = k.attnum
                 ORDER BY k.position)
    FROM pg_index x
    JOIN pg_class i ON i.oid = x.indexrelid
    JOIN pg_class t ON t.oid = x.indrelid
    WHERE t.relnamespace = 'public'::regnamespace
      AND NOT EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conindid = x.indexrelid)
"""
KINDS = {"p": "primary key", "u": "unique", "f": "foreign key", "c": "check"}


def private_names() -> frozenset[str]:
    lines = (line.strip() for line in EXCLUSIONS_FILE.read_text(encoding="utf-8").splitlines())
    return frozenset(line for line in lines if line and not line.startswith("#"))


def named_objects(url: str) -> list[NamedObject]:
    engine = sa.create_engine(url)
    try:
        with engine.connect() as connection:
            constraints = connection.execute(sa.text(CONSTRAINTS)).all()
            indexes = connection.execute(sa.text(INDEXES)).all()
    finally:
        engine.dispose()
    found = [
        NamedObject(KINDS[kind], name, table, tuple(columns), referred)
        for kind, name, table, columns, referred in constraints
    ] + [
        NamedObject("unique index" if unique else "index", name, table, tuple(columns), None, plain)
        for name, table, unique, plain, columns in indexes
    ]
    private = private_names()
    return [named for named in found if named.table not in private and named.name not in private]


@pytest.mark.req("CTR-R16")
def test_every_constraint_and_index_of_the_migrated_database_follows_the_convention(
    cloned_database: ClonedDatabase,
) -> None:
    found = named_objects(cloned_database.owner_url)

    # A query that finds nothing would pass for the wrong reason.
    assert {named.name for named in found} >= {"pk_project_identity", "pk_email_outbox"}
    assert violations(found) == []


@pytest.mark.req("CTR-R16")
def test_a_constraint_added_with_a_name_of_the_tool_is_found(
    cloned_database: ClonedDatabase,
) -> None:
    engine = sa.create_engine(cloned_database.owner_url)
    try:
        with engine.begin() as connection:
            connection.execute(sa.text("CREATE TABLE probe (id integer PRIMARY KEY, name text)"))
            connection.execute(sa.text("CREATE INDEX ON probe (name)"))
    finally:
        engine.dispose()

    problems = violations(named_objects(cloned_database.owner_url))

    assert sorted(problem.split(":")[0] for problem in problems) == ["probe_name_idx", "probe_pkey"]
