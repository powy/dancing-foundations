"""The authentication package's tables on a real database (ADR-0072, ADR-0081, ADR-0079).

Each test works on its own copy of the migrated database, with the real roles: the owner writes
what a test needs, the application role is the one whose rights are checked.
"""

import uuid

import foundation_auth
import pytest
import sqlalchemy as sa
from database_access import owner_query
from database_server import ClonedDatabase
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.retention import RETENTION_REGISTRY

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

# What the application role may do with each table, as the revisions grant it (ADR-0081).
DECLARED_RIGHTS = {
    "accounts": {"SELECT", "INSERT", "UPDATE"},
    "sign_in_methods": {"SELECT", "INSERT", "DELETE"},
    "credentials": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "sessions": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "auth_tokens": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "auth_factors": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "auth_events": {"SELECT", "INSERT"},
    "rate_limit_counters": {"SELECT", "INSERT", "UPDATE"},
    "oidc_exchanges": {"SELECT", "INSERT", "UPDATE", "DELETE"},
}
COLUMN_RIGHTS = ("SELECT", "INSERT", "UPDATE", "REFERENCES")
ALL_RIGHTS = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
    "MAINTAIN",
)
HASH = "'\\x" + "ab" * 32 + "'"
ARGON2 = "'$argon2id$v=19$m=19456,t=2,p=1$c2FsdA$aGFzaA'"


def run(url: str, statement: str, **parameters: object) -> list[tuple[object, ...]]:
    engine = sa.create_engine(url)
    try:
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement), parameters)
            return [tuple(row) for row in result] if result.returns_rows else []
    finally:
        engine.dispose()


def add_account(database: ClonedDatabase, email: str = "ada@example.org") -> uuid.UUID:
    identifier = uuid.uuid7()
    owner_query(
        database,
        f"INSERT INTO accounts (id, email, email_verified_at) VALUES ('{identifier}', '{email}', now())",  # noqa: S608
    )
    return identifier


def rights_of(database: ClonedDatabase, table: str) -> set[str]:
    found = set()
    for privilege in ALL_RIGHTS:
        query = f"SELECT has_table_privilege('{table}', '{privilege}')"  # noqa: S608
        if run(database.application_url, query) == [(True,)]:
            found.add(privilege)
        # A right on one column only is a right too (ADR-0081: an excess fails).
        if privilege in COLUMN_RIGHTS:
            column_query = f"SELECT has_any_column_privilege('{table}', '{privilege}')"  # noqa: S608
            if run(database.application_url, column_query) == [(True,)]:
                found.add(privilege)
    return found


def test_the_package_declares_the_tables_its_revisions_create(
    cloned_database: ClonedDatabase,
) -> None:
    present = {
        str(name)
        for (name,) in owner_query(
            cloned_database,
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'",
        )
    }

    assert foundation_auth.TABLE_NAMES == set(DECLARED_RIGHTS)
    assert foundation_auth.TABLE_NAMES <= present


def test_the_application_role_has_exactly_the_declared_rights(
    cloned_database: ClonedDatabase,
) -> None:
    found = {table: rights_of(cloned_database, table) for table in DECLARED_RIGHTS}

    assert found == DECLARED_RIGHTS


def test_every_table_of_the_package_is_in_the_retention_registry() -> None:
    assert foundation_auth.TABLE_NAMES <= RETENTION_REGISTRY.keys()


def test_an_account_address_is_unique_and_stored_normalized(
    cloned_database: ClonedDatabase,
) -> None:
    add_account(cloned_database)

    with pytest.raises(IntegrityError, match="uq_accounts_email"):
        add_account(cloned_database)
    for refused in ("Ada@example.org", " ada2@example.org", "no-at-sign", "@example.org"):
        with pytest.raises(IntegrityError, match="ck_accounts_email_is_normalized"):
            add_account(cloned_database, refused)


def test_an_account_has_a_known_status_and_a_verified_address(
    cloned_database: ClonedDatabase,
) -> None:
    identifier = add_account(cloned_database)

    select_status = f"SELECT status FROM accounts WHERE id = '{identifier}'"  # noqa: S608
    assert owner_query(cloned_database, select_status) == [("active",)]
    with pytest.raises(IntegrityError, match="ck_accounts_status_known"):
        owner_query(cloned_database, "UPDATE accounts SET status = 'gone'")
    with pytest.raises(IntegrityError, match="email_verified_at"):
        owner_query(
            cloned_database, "INSERT INTO accounts (id, email) VALUES (gen_random_uuid(), 'x@y.z')"
        )


def test_a_sign_in_method_is_unique_by_issuer_and_subject_and_its_credential_follows_it(
    cloned_database: ClonedDatabase,
) -> None:
    account = add_account(cloned_database)
    other = add_account(cloned_database, "grace@example.org")
    method = uuid.uuid7()
    insert = "INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES ('{}', '{}', '{}', '{}')"
    owner_query(cloned_database, insert.format(method, account, "local", account))
    owner_query(
        cloned_database,
        f"INSERT INTO credentials (sign_in_method_id, password_hash) VALUES ('{method}', {ARGON2})",  # noqa: S608
    )

    owner_query(cloned_database, insert.format(uuid.uuid7(), account, "https://idp.example", "s1"))
    with pytest.raises(IntegrityError, match="uq_sign_in_methods_issuer_subject"):
        owner_query(
            cloned_database, insert.format(uuid.uuid7(), other, "https://idp.example", "s1")
        )
    with pytest.raises(IntegrityError, match="ck_sign_in_methods_local_subject_is_account_id"):
        owner_query(cloned_database, insert.format(uuid.uuid7(), other, "local", account.hex))
    owner_query(cloned_database, f"DELETE FROM sign_in_methods WHERE id = '{method}'")  # noqa: S608
    assert owner_query(cloned_database, "SELECT count(*) FROM credentials") == [(0,)]


def test_a_credential_holds_an_argon2id_hash_only(cloned_database: ClonedDatabase) -> None:
    account = add_account(cloned_database)
    method = uuid.uuid7()
    owner_query(
        cloned_database,
        f"INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES ('{method}', '{account}', 'https://idp.example', 'x')",  # noqa: S608
    )

    with pytest.raises(IntegrityError, match="ck_credentials_hash_is_argon2id"):
        owner_query(
            cloned_database,
            f"INSERT INTO credentials (sign_in_method_id, password_hash) VALUES ('{method}', 'plain')",  # noqa: S608
        )


def test_a_session_stores_a_32_byte_hash_once_and_a_known_transport(
    cloned_database: ClonedDatabase,
) -> None:
    account = add_account(cloned_database)
    insert = (
        "INSERT INTO sessions (id, account_id, token_hash, transport, expires_at)"
        " VALUES (gen_random_uuid(), '{}', {}, '{}', now() + interval '1 day')"
    )
    owner_query(cloned_database, insert.format(account, HASH, "cookie"))

    with pytest.raises(IntegrityError, match="uq_sessions_token_hash"):
        owner_query(cloned_database, insert.format(account, HASH, "cookie"))
    with pytest.raises(IntegrityError, match="ck_sessions_hash_is_32_bytes"):
        owner_query(cloned_database, insert.format(account, "'\\xabcd'", "cookie"))
    with pytest.raises(IntegrityError, match="ck_sessions_transport_known"):
        owner_query(cloned_database, insert.format(account, "'\\x" + "cd" * 32 + "'", "carrier"))


@pytest.mark.req("MOB-R28")
def test_the_client_name_of_a_session_is_empty_or_1_to_100_characters(
    cloned_database: ClonedDatabase,
) -> None:
    account = add_account(cloned_database)
    insert = (
        "INSERT INTO sessions (id, account_id, token_hash, transport, client_name, expires_at)"
        " VALUES (gen_random_uuid(), '{}', decode(repeat('{}', 32), 'hex'), 'bearer', {}, now())"
    )
    owner_query(cloned_database, insert.format(account, "aa", "repeat('é', 100)"))
    owner_query(cloned_database, insert.format(account, "bb", "NULL"))

    for refused in ("''", "repeat('x', 101)"):
        with pytest.raises(IntegrityError, match="ck_sessions_client_name_length"):
            owner_query(cloned_database, insert.format(account, "cc", refused))


def test_a_pending_sign_up_has_no_account_and_the_other_tokens_have_one(
    cloned_database: ClonedDatabase,
) -> None:
    account = add_account(cloned_database)
    insert = (
        "INSERT INTO auth_tokens (id, purpose, token_hash, account_id, email, expires_at)"
        " VALUES (gen_random_uuid(), '{}', {}, {}, 'new@example.org', now() + interval '1 hour')"
    )
    owner_query(cloned_database, insert.format("sign_up", HASH, "NULL"))
    owner_query(
        cloned_database, insert.format("password_reset", "'\\x" + "cd" * 32 + "'", f"'{account}'")
    )

    with pytest.raises(IntegrityError, match="ck_auth_tokens_account_unless_sign_up"):
        owner_query(
            cloned_database, insert.format("sign_up", "'\\x" + "ef" * 32 + "'", f"'{account}'")
        )
    with pytest.raises(IntegrityError, match="ck_auth_tokens_account_unless_sign_up"):
        owner_query(
            cloned_database, insert.format("email_change", "'\\x" + "ef" * 32 + "'", "NULL")
        )
    with pytest.raises(IntegrityError, match="ck_auth_tokens_purpose_known"):
        owner_query(
            cloned_database, insert.format("magic", "'\\x" + "ef" * 32 + "'", f"'{account}'")
        )
    with pytest.raises(IntegrityError, match="uq_auth_tokens_token_hash"):
        owner_query(cloned_database, insert.format("sign_up", HASH, "NULL"))


def test_a_token_is_consumed_once_by_one_atomic_statement(
    cloned_database: ClonedDatabase,
) -> None:
    owner_query(
        cloned_database,
        "INSERT INTO auth_tokens (id, purpose, token_hash, email, expires_at)"  # noqa: S608
        f" VALUES (gen_random_uuid(), 'sign_up', {HASH}, 'new@example.org', now() + interval '1 hour')",
    )
    consume = (
        "UPDATE auth_tokens SET consumed_at = now()"  # noqa: S608
        f" WHERE token_hash = {HASH} AND consumed_at IS NULL AND expires_at > now() RETURNING email"
    )

    assert run(cloned_database.application_url, consume) == [("new@example.org",)]
    assert run(cloned_database.application_url, consume) == []


def test_the_log_is_append_only_for_the_application_role(
    cloned_database: ClonedDatabase,
) -> None:
    url = cloned_database.application_url
    run(
        url,
        "INSERT INTO auth_events (id, occurred_at, actor_type, action)"
        " VALUES (gen_random_uuid(), now(), 'system', 'auth.sign_in_failed')",
    )

    assert run(url, "SELECT count(*) FROM auth_events") == [(1,)]
    for statement in (
        "UPDATE auth_events SET action = 'x'",
        "DELETE FROM auth_events",
        "TRUNCATE auth_events",
        "DROP TABLE auth_events",
        "ALTER TABLE auth_events DISABLE TRIGGER auth_events_recorded_at",
    ):
        with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
            run(url, statement)


def test_the_recording_date_belongs_to_the_database(cloned_database: ClonedDatabase) -> None:
    run(
        cloned_database.application_url,
        "INSERT INTO auth_events (id, occurred_at, recorded_at, actor_type, action)"
        " VALUES (gen_random_uuid(), now(), '2001-01-01', 'system', 'auth.sign_in_failed')",
    )

    assert run(
        cloned_database.owner_url,
        "SELECT recorded_at > now() - interval '1 minute' FROM auth_events",
    ) == [(True,)]


def test_the_log_has_no_foreign_key_to_or_from_it(cloned_database: ClonedDatabase) -> None:
    found = owner_query(
        cloned_database,
        "SELECT conname FROM pg_constraint WHERE contype = 'f'"
        " AND ('auth_events'::regclass IN (conrelid, confrelid))",
    )

    assert found == []


def old_and_recent_events(database: ClonedDatabase) -> None:
    """Three lines: a minute past 12 months old, a minute short of it, and recent."""
    for age in ("12 months 1 minute", "12 months -1 minute", "1 day"):
        owner_query(database, "ALTER TABLE auth_events DISABLE TRIGGER auth_events_recorded_at")
        owner_query(
            database,
            "INSERT INTO auth_events (id, occurred_at, recorded_at, actor_type, action)"  # noqa: S608
            f" VALUES (gen_random_uuid(), now(), now() - interval '{age}', 'system', 'auth.sign_out')",
        )
        owner_query(database, "ALTER TABLE auth_events ENABLE TRIGGER auth_events_recorded_at")


def test_the_purge_removes_the_lines_older_than_twelve_months_and_keeps_the_others(
    cloned_database: ClonedDatabase,
) -> None:
    old_and_recent_events(cloned_database)

    removed = run(cloned_database.application_url, "SELECT purge_auth_events(100)")

    assert removed == [(1,)]
    assert run(cloned_database.application_url, "SELECT count(*) FROM auth_events") == [(2,)]


def test_the_purge_takes_at_most_the_batch_it_is_given(cloned_database: ClonedDatabase) -> None:
    owner_query(cloned_database, "ALTER TABLE auth_events DISABLE TRIGGER auth_events_recorded_at")
    owner_query(
        cloned_database,
        "INSERT INTO auth_events (id, occurred_at, recorded_at, actor_type, action)"
        " SELECT gen_random_uuid(), now(), now() - interval '2 years', 'system', 'auth.sign_out'"
        " FROM generate_series(1, 5)",
    )

    assert run(cloned_database.application_url, "SELECT purge_auth_events(2)") == [(2,)]
    assert run(cloned_database.application_url, "SELECT count(*) FROM auth_events") == [(3,)]


def test_the_purge_never_takes_more_than_ten_thousand_lines_at_once(
    cloned_database: ClonedDatabase,
) -> None:
    owner_query(cloned_database, "ALTER TABLE auth_events DISABLE TRIGGER auth_events_recorded_at")
    owner_query(
        cloned_database,
        "INSERT INTO auth_events (id, occurred_at, recorded_at, actor_type, action)"
        " SELECT gen_random_uuid(), now(), now() - interval '2 years', 'system', 'auth.sign_out'"
        " FROM generate_series(1, 10001)",
    )

    assert run(cloned_database.application_url, "SELECT purge_auth_events(20000)") == [(10000,)]


def test_the_purge_function_is_for_the_application_role_alone(
    cloned_database: ClonedDatabase,
) -> None:
    rows = owner_query(
        cloned_database,
        "SELECT prosecdef, proconfig, has_function_privilege('public', oid, 'EXECUTE')"
        " FROM pg_proc WHERE proname = 'purge_auth_events'",
    )

    assert rows == [(True, ["search_path=pg_catalog, pg_temp", "TimeZone=UTC"], False)]


def test_the_log_refuses_an_actor_type_it_does_not_know(
    cloned_database: ClonedDatabase,
) -> None:
    with pytest.raises(IntegrityError, match="ck_auth_events_actor_type_known"):
        owner_query(
            cloned_database,
            "INSERT INTO auth_events (id, occurred_at, actor_type, action)"
            " VALUES (gen_random_uuid(), now(), 'robot', 'x')",
        )


def test_an_address_longer_than_254_bytes_is_refused_in_both_tables(
    cloned_database: ClonedDatabase,
) -> None:
    long_address = "a" * 251 + "@b.c"

    with pytest.raises(IntegrityError, match="ck_accounts_email_is_at_most_254_bytes"):
        add_account(cloned_database, long_address)
    with pytest.raises(IntegrityError, match="ck_auth_tokens_email_is_normalized"):
        owner_query(
            cloned_database,
            "INSERT INTO auth_tokens (id, purpose, token_hash, email, expires_at)"  # noqa: S608
            f" VALUES (gen_random_uuid(), 'sign_up', {HASH}, '{long_address}', now())",
        )
    with pytest.raises(IntegrityError, match="ck_auth_tokens_email_is_normalized"):
        owner_query(
            cloned_database,
            "INSERT INTO auth_tokens (id, purpose, token_hash, email, expires_at)"  # noqa: S608
            f" VALUES (gen_random_uuid(), 'sign_up', {HASH}, 'Mixed@Case.org', now())",
        )


def test_the_session_level_and_the_event_details_are_constrained(
    cloned_database: ClonedDatabase,
) -> None:
    account = add_account(cloned_database)

    with pytest.raises(IntegrityError, match="ck_sessions_aal_known"):
        owner_query(
            cloned_database,
            "INSERT INTO sessions (id, account_id, token_hash, transport, aal, expires_at)"  # noqa: S608
            f" VALUES (gen_random_uuid(), '{account}', {HASH}, 'cookie', 4, now())",
        )
    with pytest.raises(IntegrityError, match="ck_auth_events_details_is_object"):
        owner_query(
            cloned_database,
            "INSERT INTO auth_events (id, occurred_at, actor_type, action, details)"
            " VALUES (gen_random_uuid(), now(), 'system', 'x', '[]')",
        )
