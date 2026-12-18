"""The audit log's table on a real database: append-only, with the real roles (ADR-0077, ADR-0081).

Each test works on its own copy of the migrated database: the owner writes what a test needs,
the application role is the one whose rights are checked.
"""

import pytest
import sqlalchemy as sa
from database_access import owner_query
from database_server import ClonedDatabase
from sqlalchemy.exc import IntegrityError, ProgrammingError

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

INSERT = (
    "INSERT INTO audit_events (id, occurred_at, actor_type, action)"
    " VALUES (gen_random_uuid(), now(), 'account', 'organization.created')"
)
INSERT_AT = (
    "INSERT INTO audit_events (id, occurred_at, recorded_at, actor_type, action)"
    " SELECT gen_random_uuid(), now(), now() - interval '{age}', 'system', 'organization.renamed'"
    " FROM generate_series(1, {count})"
)


def run(url: str, statement: str) -> list[tuple[object, ...]]:
    engine = sa.create_engine(url)
    try:
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement))
            return [tuple(row) for row in result] if result.returns_rows else []
    finally:
        engine.dispose()


def insert_aged(database: ClonedDatabase, age: str, count: int = 1) -> None:
    """Lines recorded `age` ago: the owner pauses the trigger that stamps the recording date."""
    trigger = "ALTER TABLE audit_events {} TRIGGER audit_events_recorded_at"
    owner_query(database, trigger.format("DISABLE"))
    owner_query(database, INSERT_AT.format(age=age, count=count))
    owner_query(database, trigger.format("ENABLE"))


def test_the_application_role_reads_and_inserts_log_lines(
    cloned_database: ClonedDatabase,
) -> None:
    url = cloned_database.application_url

    run(url, INSERT)

    assert run(url, "SELECT count(*) FROM audit_events") == [(1,)]


def test_the_application_role_cannot_change_or_delete_a_log_line_or_the_table(
    cloned_database: ClonedDatabase,
) -> None:
    url = cloned_database.application_url
    run(url, INSERT)

    for statement in (
        "UPDATE audit_events SET action = 'x'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
        "DROP TABLE audit_events",
        "ALTER TABLE audit_events DISABLE TRIGGER audit_events_recorded_at",
        "ALTER TABLE audit_events DROP COLUMN details",
        "DROP FUNCTION purge_audit_events(integer)",
    ):
        with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
            run(url, statement)

    assert run(url, "SELECT count(*) FROM audit_events") == [(1,)]


def test_the_application_role_has_exactly_select_and_insert_on_the_log(
    cloned_database: ClonedDatabase,
) -> None:
    rights = (
        "SELECT",
        "INSERT",
        "UPDATE",
        "DELETE",
        "TRUNCATE",
        "REFERENCES",
        "TRIGGER",
        "MAINTAIN",
    )
    held = set()
    for right in rights:
        queries = [f"SELECT has_table_privilege(current_user, 'audit_events', '{right}')"]  # noqa: S608
        # A right on one column only is a right too (ADR-0081: an excess fails).
        if right in ("SELECT", "INSERT", "UPDATE", "REFERENCES"):
            queries.append(
                f"SELECT has_any_column_privilege(current_user, 'audit_events', '{right}')"
            )  # noqa: S608
        if any(run(cloned_database.application_url, q) == [(True,)] for q in queries):
            held.add(right)

    assert held == {"SELECT", "INSERT"}


def test_the_recording_date_belongs_to_the_database(cloned_database: ClonedDatabase) -> None:
    run(
        cloned_database.application_url,
        "INSERT INTO audit_events (id, occurred_at, recorded_at, actor_type, action)"
        " VALUES (gen_random_uuid(), now(), '2001-01-01', 'system', 'organization.renamed')",
    )

    assert run(
        cloned_database.owner_url,
        "SELECT recorded_at > now() - interval '1 minute' FROM audit_events",
    ) == [(True,)]


def test_no_foreign_key_points_to_or_from_the_log(cloned_database: ClonedDatabase) -> None:
    found = owner_query(
        cloned_database,
        "SELECT conname FROM pg_constraint WHERE contype = 'f'"
        " AND ('audit_events'::regclass IN (conrelid, confrelid))",
    )

    assert found == []


def test_deleting_what_a_line_names_leaves_the_line(cloned_database: ClonedDatabase) -> None:
    owner_query(
        cloned_database,
        "INSERT INTO organizations (id, is_personal, name) VALUES"
        " ('018f0000-0000-7000-8000-000000000001', false, 'Acme')",
    )
    owner_query(
        cloned_database,
        "INSERT INTO audit_events (id, occurred_at, actor_type, organization_id, action)"
        " VALUES (gen_random_uuid(), now(), 'system',"
        " '018f0000-0000-7000-8000-000000000001', 'organization.created')",
    )

    owner_query(cloned_database, "DELETE FROM organizations")

    assert owner_query(cloned_database, "SELECT count(*) FROM audit_events") == [(1,)]


def test_the_purge_removes_the_lines_older_than_twelve_months_and_keeps_the_others(
    cloned_database: ClonedDatabase,
) -> None:
    # A minute past 12 months old, a minute short of it, and recent.
    for age in ("12 months 1 minute", "12 months -1 minute", "1 day"):
        insert_aged(cloned_database, age)

    removed = run(cloned_database.application_url, "SELECT purge_audit_events(100)")

    assert removed == [(1,)]
    assert run(cloned_database.application_url, "SELECT count(*) FROM audit_events") == [(2,)]


def test_the_purge_takes_at_most_the_batch_it_is_given(cloned_database: ClonedDatabase) -> None:
    insert_aged(cloned_database, "2 years", 5)

    assert run(cloned_database.application_url, "SELECT purge_audit_events(2)") == [(2,)]
    assert run(cloned_database.application_url, "SELECT count(*) FROM audit_events") == [(3,)]


def test_the_purge_never_takes_more_than_ten_thousand_lines_at_once(
    cloned_database: ClonedDatabase,
) -> None:
    insert_aged(cloned_database, "2 years", 10001)

    assert run(cloned_database.application_url, "SELECT purge_audit_events(20000)") == [(10000,)]


def test_the_purge_function_is_for_the_application_role_alone(
    cloned_database: ClonedDatabase,
) -> None:
    rows = owner_query(
        cloned_database,
        "SELECT prosecdef, proconfig, has_function_privilege('public', oid, 'EXECUTE')"
        " FROM pg_proc WHERE proname = 'purge_audit_events'",
    )

    assert rows == [(True, ["search_path=pg_catalog, pg_temp", "TimeZone=UTC"], False)]


def test_the_log_refuses_an_actor_type_it_does_not_know(cloned_database: ClonedDatabase) -> None:
    with pytest.raises(IntegrityError, match="ck_audit_events_actor_type_known"):
        run(
            cloned_database.application_url,
            "INSERT INTO audit_events (id, occurred_at, actor_type, action)"
            " VALUES (gen_random_uuid(), now(), 'robot', 'organization.created')",
        )


def test_the_log_refuses_details_that_are_not_an_object(cloned_database: ClonedDatabase) -> None:
    with pytest.raises(IntegrityError, match="ck_audit_events_details_is_object"):
        run(
            cloned_database.application_url,
            "INSERT INTO audit_events (id, occurred_at, actor_type, action, details)"
            " VALUES (gen_random_uuid(), now(), 'system', 'organization.created', '[]')",
        )
