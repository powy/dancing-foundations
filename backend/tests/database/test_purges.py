"""The purges of the retention registry, on a real database (ADR-0079, point 7).

Each purge deletes what its condition allows and keeps what is still needed: a row the day before
its delay ends, and a row that can still be used however old, stay. The two logs are purged by
their database functions, whose own tests are `test_audit_table.py` and `test_auth_tables.py`;
here the task's function through the application role.
"""

import asyncio

import pytest
from database_access import business_session, engine_for, owner_query
from database_server import ClonedDatabase
from test_audit_events import create_account, new_id, team_organization

from app.core.database import create_session_factory
from app.platform.tasks import purges
from app.platform.webhooks.service import store_and_queue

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


def add_session(  # noqa: PLR0913 - the columns of one row
    database: ClonedDatabase,
    account_id: str,
    *,
    expires: str,
    last_seen: str = "1 minute",
    revoked: str | None = None,
    transport: str = "cookie",
) -> None:
    revoked_at = "NULL" if revoked is None else f"now() - interval '{revoked}'"
    owner_query(
        database,
        "INSERT INTO sessions (id, account_id, token_hash, transport, created_at, last_seen_at,"  # noqa: S608
        " reauthenticated_at, expires_at, revoked_at) VALUES"
        f" (gen_random_uuid(), '{account_id}', {HASH}, '{transport}', now() - interval '200 days',"
        f" now() - interval '{last_seen}', now() - interval '200 days',"
        f" now() - interval '{expires}', {revoked_at})",
    )


def purge_sessions(database: ClonedDatabase) -> int:
    return run_purge(
        database,
        "purge_expired_sessions_in_batches",
        cookie_idle_seconds=IDLE_SECONDS,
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
        add_session(
            cloned_database, account_id, expires="-60 days", last_seen=last_seen, transport="bearer"
        )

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
        add_session(
            cloned_database,
            account_id,
            expires="-60 days",
            last_seen=last_seen,
            transport=transport,
        )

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


def add_webhook_event(
    database: ClonedDatabase, *, received: str, processed: str | None, job: str | None = None
) -> None:
    """An event and, with `job`, its processing job in that status, written as the route does."""
    delivery_id = new_id()

    async def store() -> None:
        async with business_session(database) as session:
            await store_and_queue(
                session,
                provider="resend",
                delivery_id=delivery_id,
                event_type="email.bounced",
                payload="{}",
            )
            await session.commit()

    asyncio.run(store())
    processed_at = "NULL" if processed is None else f"now() - interval '{processed}'"
    ((event_id,),) = owner_query(
        database,
        f"UPDATE webhook_events SET received_at = now() - interval '{received}',"  # noqa: S608
        f" processed_at = {processed_at} WHERE delivery_id = '{delivery_id}' RETURNING id",
    )
    its_job = f"args->>'event_id' = '{event_id}'"
    if job is None:
        owner_query(database, f"DELETE FROM procrastinate_jobs WHERE {its_job}")  # noqa: S608
    else:
        owner_query(
            database,
            f"UPDATE procrastinate_jobs SET status = '{job}' WHERE {its_job}",  # noqa: S608
        )


def test_the_webhook_purge_counts_from_the_reception_of_a_processed_event(
    cloned_database: ClonedDatabase,
) -> None:
    add_webhook_event(cloned_database, received=OLD, processed=OLD)
    # Processed late: the delay still starts at the reception.
    add_webhook_event(cloned_database, received=OLD, processed="1 minute", job="succeeded")
    add_webhook_event(cloned_database, received=RECENT, processed=RECENT)

    assert run_purge(cloned_database, "purge_webhook_events_in_batches") == 2
    assert count(cloned_database, "webhook_events") == 1
    assert run_purge(cloned_database, "purge_webhook_events_in_batches") == 0


@pytest.mark.parametrize("job", ["todo", "doing", "aborting"])
def test_the_webhook_purge_never_takes_an_event_whose_job_can_still_run(
    cloned_database: ClonedDatabase, job: str
) -> None:
    add_webhook_event(cloned_database, received="90 days", processed=None, job=job)

    assert run_purge(cloned_database, "purge_webhook_events_in_batches") == 0
    assert count(cloned_database, "webhook_events") == 1


@pytest.mark.parametrize("job", ["failed", "cancelled", "aborted", None])
def test_the_webhook_purge_takes_an_event_whose_processing_was_given_up(
    cloned_database: ClonedDatabase, job: str | None
) -> None:
    add_webhook_event(cloned_database, received=OLD, processed=None, job=job)
    add_webhook_event(cloned_database, received=RECENT, processed=None, job=job)
    # Its own job decides, not another event's.
    add_webhook_event(cloned_database, received="90 days", processed=None, job="todo")

    assert run_purge(cloned_database, "purge_webhook_events_in_batches") == 1
    assert count(cloned_database, "webhook_events") == 2
    assert owner_query(
        cloned_database,
        "SELECT count(*) FROM webhook_events WHERE received_at < now() - interval '60 days'",
    ) == [(1,)]


def test_the_mark_purge_takes_only_a_mark_whose_address_the_account_no_longer_has(
    cloned_database: ClonedDatabase,
) -> None:
    current, _ = create_account(cloned_database)
    moved, _ = create_account(cloned_database)
    for account_id in (current, moved):
        owner_query(
            cloned_database,
            "INSERT INTO email_deliverability (account_id, address, reason, marked_at)"  # noqa: S608
            f" SELECT id, email, 'bounced', now() - interval '90 days' FROM accounts"
            f" WHERE id = '{account_id}'",
        )
    owner_query(
        cloned_database,
        f"UPDATE accounts SET email = 'x{new_id()}@example.org' WHERE id = '{moved}'",  # noqa: S608
    )
    # Another account has taken the former address: the mark is still not of its own account's.
    taker, _ = create_account(cloned_database)
    owner_query(
        cloned_database,
        "UPDATE accounts SET email = mark.address FROM email_deliverability AS mark"  # noqa: S608
        f" WHERE mark.account_id = '{moved}' AND accounts.id = '{taker}'",
    )

    assert run_purge(cloned_database, "purge_stale_deliverability_marks_in_batches") == 1
    ((kept,),) = owner_query(cloned_database, "SELECT account_id FROM email_deliverability")
    assert str(kept) == str(current)
    assert run_purge(cloned_database, "purge_stale_deliverability_marks_in_batches") == 0


def test_a_purge_goes_on_batch_after_batch_until_a_batch_is_not_full(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(purges, "PURGE_BATCH_SIZE", 2)
    for _ in range(5):
        add_email(cloned_database, "sent", OLD)

    assert run_purge(cloned_database, "purge_email_outbox_in_batches") == 5
    assert count(cloned_database, "email_outbox") == 0
