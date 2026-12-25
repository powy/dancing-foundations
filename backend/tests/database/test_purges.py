"""The purges of the retention registry, on a real database (ADR-0079, point 7).

Each purge deletes what its condition allows and keeps what is still needed: a row the day before
its delay ends, and a row that can still be used however old, stay. The two logs are purged by
their database functions, whose own tests are `test_audit_table.py` and `test_auth_tables.py`;
here the task's function through the application role.
"""

import asyncio

import pytest
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from test_audit_events import create_account, new_id, team_organization

from app.core.database import create_session_factory
from app.platform.tasks import purges

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

OLD = "31 days"
RECENT = "29 days"
OLD_CREDENTIAL = "8 days"
RECENT_CREDENTIAL = "6 days"
HASH = "decode(md5(gen_random_uuid()::text) || md5(gen_random_uuid()::text), 'hex')"
IDLE_SECONDS = 14 * 24 * 3600
BEARER_IDLE_SECONDS = 90 * 24 * 3600


def run_purge(database: ClonedDatabase, purge: str, **options: int) -> int:
    async def run() -> int:
        engine = engine_for(database)
        try:
            function = getattr(purges, purge)
            return int(await function(create_session_factory(engine), **options))
        finally:
            await engine.dispose()

    return asyncio.run(run())


def count(database: ClonedDatabase, table: str) -> int:
    return int(str(owner_query(database, f"SELECT count(*) FROM {table}")[0][0]))  # noqa: S608


def add_email(database: ClonedDatabase, status: str, finished_ago: str | None) -> None:
    content = "'subject', 'text', NULL" if status == "queued" else "NULL, NULL, NULL"
    finished = "NULL" if finished_ago is None else f"now() - interval '{finished_ago}'"
    owner_query(
        database,
        "INSERT INTO email_outbox (id, recipient, subject, text_body, html_body, status,"  # noqa: S608
        f" finished_at) VALUES (gen_random_uuid(), 'a@example.org', {content}, '{status}',"
        f" {finished})",
    )


def test_the_outbox_purge_removes_the_final_rows_past_thirty_days_and_never_a_queued_one(
    cloned_database: ClonedDatabase,
) -> None:
    add_email(cloned_database, "sent", OLD)
    add_email(cloned_database, "failed", OLD)
    add_email(cloned_database, "sent", RECENT)
    add_email(cloned_database, "failed", "1 minute")
    # A queued row has no end, however long it has waited.
    owner_query(
        cloned_database,
        "INSERT INTO email_outbox (id, recipient, subject, text_body, status, created_at)"
        " VALUES (gen_random_uuid(), 'a@example.org', 's', 't', 'queued', now() - interval '90 days')",
    )

    assert run_purge(cloned_database, "purge_email_outbox_in_batches") == 2
    assert count(cloned_database, "email_outbox") == 3
    assert owner_query(
        cloned_database, "SELECT count(*) FROM email_outbox WHERE status = 'queued'"
    ) == [(1,)]
    assert run_purge(cloned_database, "purge_email_outbox_in_batches") == 0


def add_invitation(  # noqa: PLR0913 - the columns of one row
    database: ClonedDatabase,
    organization_id: str,
    sender: str,
    *,
    expires: str,
    accepted: str | None = None,
    revoked: str | None = None,
) -> None:
    def moment(ago: str | None) -> str:
        return "NULL" if ago is None else f"now() - interval '{ago}'"

    owner_query(
        database,
        "INSERT INTO invitations (id, organization_id, email, role, token_hash, invited_by,"  # noqa: S608
        " language, expires_at, accepted_at, revoked_at) VALUES"
        f" ('{new_id()}', '{organization_id}', 'x{new_id()}@example.org', 'member', {HASH},"
        f" '{sender}', 'en', {moment(expires)}, {moment(accepted)}, {moment(revoked)})",
    )


def test_the_invitation_purge_counts_from_the_first_end_and_never_takes_an_open_one(
    cloned_database: ClonedDatabase,
) -> None:
    sender, _ = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(sender, "owner")])
    # Expired 31 days ago; accepted 31 days ago (its expiry is still ahead); revoked 31 days ago.
    add_invitation(cloned_database, organization_id, sender, expires=OLD)
    add_invitation(cloned_database, organization_id, sender, expires="-3 days", accepted=OLD)
    add_invitation(cloned_database, organization_id, sender, expires="-3 days", revoked=OLD)
    # Expired 29 days ago; accepted 29 days ago; open and expiring in 3 days; open since 90 days
    # but not yet expired.
    add_invitation(cloned_database, organization_id, sender, expires=RECENT)
    add_invitation(cloned_database, organization_id, sender, expires="-3 days", accepted=RECENT)
    add_invitation(cloned_database, organization_id, sender, expires="-3 days")
    add_invitation(cloned_database, organization_id, sender, expires="-1 day")
    owner_query(cloned_database, "UPDATE invitations SET created_at = now() - interval '90 days'")

    assert run_purge(cloned_database, "purge_invitations_in_batches") == 3
    assert count(cloned_database, "invitations") == 4
    assert run_purge(cloned_database, "purge_invitations_in_batches") == 0


def add_session(
    database: ClonedDatabase,
    account_id: str,
    *,
    expires: str,
    last_seen: str = "1 minute",
    revoked: str | None = None,
) -> None:
    revoked_at = "NULL" if revoked is None else f"now() - interval '{revoked}'"
    owner_query(
        database,
        "INSERT INTO sessions (id, account_id, token_hash, transport, created_at, last_seen_at,"  # noqa: S608
        " reauthenticated_at, expires_at, revoked_at) VALUES"
        f" (gen_random_uuid(), '{account_id}', {HASH}, 'cookie', now() - interval '200 days',"
        f" now() - interval '{last_seen}', now() - interval '200 days',"
        f" now() - interval '{expires}', {revoked_at})",
    )


def add_idle_session(
    database: ClonedDatabase, account_id: str, transport: str, last_seen: str
) -> None:
    owner_query(
        database,
        "INSERT INTO sessions (id, account_id, token_hash, transport, created_at, last_seen_at,"  # noqa: S608
        f" expires_at) VALUES (gen_random_uuid(), '{account_id}', {HASH}, '{transport}',"
        f" now() - interval '200 days', now() - interval '{last_seen}', now() + interval '60 days')",
    )


def purge_sessions(database: ClonedDatabase) -> int:
    return run_purge(
        database,
        "purge_expired_sessions_in_batches",
        idle_seconds=IDLE_SECONDS,
        bearer_idle_seconds=BEARER_IDLE_SECONDS,
    )


def test_the_session_purge_counts_from_the_absolute_expiry_the_idle_expiry_or_the_revocation(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    # Absolute expiry 8 days ago.
    add_session(cloned_database, account_id, expires=OLD_CREDENTIAL)
    # Idle: last used 14 + 8 days ago, absolute expiry far ahead.
    add_session(cloned_database, account_id, expires="-60 days", last_seen="22 days")
    # Revoked 8 days ago, absolute expiry far ahead.
    add_session(cloned_database, account_id, expires="-60 days", revoked=OLD_CREDENTIAL)
    # Not yet 7 days past an end: absolute, idle, revoked.
    add_session(cloned_database, account_id, expires=RECENT_CREDENTIAL)
    add_session(cloned_database, account_id, expires="-60 days", last_seen="20 days")
    add_session(cloned_database, account_id, expires="-60 days", revoked=RECENT_CREDENTIAL)
    # Live: never purged, however old it is.
    add_session(cloned_database, account_id, expires="-1 day", last_seen="1 hour")

    assert purge_sessions(cloned_database) == 3
    assert count(cloned_database, "sessions") == 4
    assert purge_sessions(cloned_database) == 0


@pytest.mark.req("CASE-MOBILE-004")
def test_the_session_purge_counts_the_idle_expiry_of_a_bearer_session_with_its_own_lifetime(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    # The first was last used 90 + 8 days ago. The second is not yet 7 days past its idle expiry;
    # the last two can still be used, though a cookie session of that age is purged.
    for last_seen in ("98 days", "95 days", "89 days", "22 days"):
        add_idle_session(cloned_database, account_id, "bearer", last_seen)

    assert purge_sessions(cloned_database) == 1
    assert count(cloned_database, "sessions") == 3


@pytest.mark.req("CASE-MOBILE-004")
def test_the_session_purge_task_reads_the_idle_lifetime_of_each_transport(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS", str(60 * 24 * 3600))
    account_id, _ = create_account(cloned_database)
    # A bearer session ends here after 60 days, a cookie one after 14; each is kept 7 days more.
    for transport, last_seen in (
        ("bearer", "68 days"),
        ("bearer", "66 days"),
        ("bearer", "22 days"),
        ("cookie", "22 days"),
        ("cookie", "20 days"),
    ):
        add_idle_session(cloned_database, account_id, transport, last_seen)

    assert run_purge(cloned_database, "_purge_expired_sessions") == 2
    assert count(cloned_database, "sessions") == 3


def add_token(
    database: ClonedDatabase, account_id: str, *, expires: str, consumed: str | None = None
) -> None:
    consumed_at = "NULL" if consumed is None else f"now() - interval '{consumed}'"
    owner_query(
        database,
        "INSERT INTO auth_tokens (id, purpose, token_hash, account_id, email, created_at,"  # noqa: S608
        " expires_at, consumed_at) VALUES"
        f" (gen_random_uuid(), 'password_reset', {HASH}, '{account_id}', 'a@example.org',"
        f" now() - interval '100 days', now() - interval '{expires}', {consumed_at})",
    )


def test_the_token_purge_counts_from_the_expiry_or_the_consumption_and_never_takes_a_pending_one(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    add_token(cloned_database, account_id, expires=OLD_CREDENTIAL)
    add_token(cloned_database, account_id, expires="-1 day", consumed=OLD_CREDENTIAL)
    add_token(cloned_database, account_id, expires=RECENT_CREDENTIAL)
    add_token(cloned_database, account_id, expires="-1 day", consumed=RECENT_CREDENTIAL)
    # Pending: it can still be used.
    add_token(cloned_database, account_id, expires="-1 day")

    assert run_purge(cloned_database, "purge_expired_auth_tokens_in_batches") == 2
    assert count(cloned_database, "auth_tokens") == 3
    assert run_purge(cloned_database, "purge_expired_auth_tokens_in_batches") == 0


def test_the_log_purges_remove_what_is_older_than_twelve_months_through_the_application_role(
    cloned_database: ClonedDatabase,
) -> None:
    owner_query(cloned_database, "ALTER TABLE auth_events DISABLE TRIGGER auth_events_recorded_at")
    owner_query(
        cloned_database, "ALTER TABLE audit_events DISABLE TRIGGER audit_events_recorded_at"
    )
    for table in ("auth_events", "audit_events"):
        for age in ("13 months", "11 months"):
            owner_query(
                cloned_database,
                f"INSERT INTO {table} (id, occurred_at, recorded_at, actor_type, action)"  # noqa: S608
                f" VALUES (gen_random_uuid(), now(), now() - interval '{age}', 'system', 'x.y')",
            )

    assert run_purge(cloned_database, "purge_auth_events_in_batches") == 1
    assert run_purge(cloned_database, "purge_audit_events_in_batches") == 1
    assert count(cloned_database, "auth_events") == 1
    assert count(cloned_database, "audit_events") == 1


def test_a_purge_goes_on_batch_after_batch_until_a_batch_is_not_full(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(purges, "PURGE_BATCH_SIZE", 2)
    for _ in range(5):
        add_email(cloned_database, "sent", OLD)

    assert run_purge(cloned_database, "purge_email_outbox_in_batches") == 5
    assert count(cloned_database, "email_outbox") == 0
