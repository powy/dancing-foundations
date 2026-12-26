"""Inactive accounts on a real database: the activity, the warning and the deletion (C08, ADR-0079).

Each test works on its own copy of the migrated database. The two runs of the workflow are called
with the time they should believe it is, and what is read back is read as the owner role.
"""

import asyncio
import datetime as dt
import uuid
from collections.abc import Iterator

import pytest
from csrf_proof import CSRF_PROOF
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from test_account_deletion import (
    add_personal_organization,
    count,
    create_account,
    scalar,
    settings_for,
    sign_in,
    status_of,
    team_organization,
)

from app.core.clock import utc_now
from app.core.retention import INACTIVE_ACCOUNT_DELAY, INACTIVITY_WARNING_DELAY
from app.main import create_app
from app.workflows.inactive_accounts import run_deletions, run_warnings

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

DELETE_TASK = "platform.accounts.delete_account"


def run_workflow(database: ClonedDatabase, which: str, now: dt.datetime) -> tuple[int, int]:
    async def run() -> tuple[int, int]:
        engine = engine_for(database)
        try:
            function = run_warnings if which == "warn" else run_deletions
            counts = await function(engine, settings_for(database), now)
            return counts.done, counts.skipped
        finally:
            await engine.dispose()

    return asyncio.run(run())


def set_activity(
    database: ClonedDatabase, account_id: str, last_active: str | None, warned: str | None = None
) -> None:
    def moment(ago: str | None) -> str:
        return "NULL" if ago is None else f"now() - interval '{ago}'"

    owner_query(
        database,
        f"UPDATE accounts SET last_active_at = {moment(last_active)},"  # noqa: S608
        f" inactivity_warned_at = {moment(warned)} WHERE id = '{account_id}'",
    )


def warnings_of(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT recipient, subject FROM email_outbox WHERE subject LIKE '%will be deleted%'"
        " OR subject LIKE '%sera supprimé%' ORDER BY recipient",
    )


def deletion_jobs(database: ClonedDatabase) -> int:
    return count(database, "procrastinate_jobs", f"task_name = '{DELETE_TASK}'")


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with TestClient(create_app(settings_for(cloned_database)), headers=CSRF_PROOF) as client:
        yield client


def test_an_account_inactive_for_two_years_is_warned_once_with_the_day_of_its_deletion(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, address = create_account(cloned_database)
    set_activity(cloned_database, account_id, "731 days")
    now = utc_now()

    assert run_workflow(cloned_database, "warn", now) == (1, 0)

    ((recipient, subject),) = warnings_of(cloned_database)
    assert recipient == address
    assert "will be deleted" in str(subject)
    assert (
        scalar(
            cloned_database,
            f"SELECT inactivity_warned_at IS NOT NULL FROM accounts WHERE id = '{account_id}'",  # noqa: S608
        )
        == "True"
    )
    deletion_date = (now + INACTIVITY_WARNING_DELAY).date().isoformat()
    assert count(cloned_database, "email_outbox", f"text_body LIKE '%{deletion_date}%'") == 1
    # Again: nothing more is sent.
    assert run_workflow(cloned_database, "warn", now) == (0, 0)
    assert len(warnings_of(cloned_database)) == 1


def test_the_warning_is_in_the_language_of_the_account_settings(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    set_activity(cloned_database, account_id, "800 days")
    owner_query(
        cloned_database,
        'UPDATE account_settings SET document = \'{"language": "fr"}\'::jsonb'  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )

    run_workflow(cloned_database, "warn", utc_now())

    ((_, subject),) = warnings_of(cloned_database)
    assert "sera supprimé" in str(subject)


def test_an_account_active_within_the_delay_or_never_measured_is_not_warned(
    cloned_database: ClonedDatabase,
) -> None:
    recent, _ = create_account(cloned_database)
    set_activity(cloned_database, recent, "729 days")
    unmeasured, _ = create_account(cloned_database)
    set_activity(cloned_database, unmeasured, None)

    assert run_workflow(cloned_database, "warn", utc_now()) == (0, 0)

    assert warnings_of(cloned_database) == []
    # Its delay starts now: it is measured, never warned for a past nobody recorded.
    assert (
        scalar(
            cloned_database,
            f"SELECT last_active_at IS NOT NULL FROM accounts WHERE id = '{unmeasured}'",  # noqa: S608
        )
        == "True"
    )
    far_future = utc_now() + INACTIVE_ACCOUNT_DELAY + dt.timedelta(days=1)
    assert run_workflow(cloned_database, "warn", far_future) == (2, 0)


def test_the_only_owner_of_a_team_with_other_members_is_never_warned_nor_deleted(
    cloned_database: ClonedDatabase,
) -> None:
    owner, _ = create_account(cloned_database)
    other, _ = create_account(cloned_database)
    team_organization(cloned_database, [(owner, "owner"), (other, "member")])
    set_activity(cloned_database, owner, "900 days")

    assert run_workflow(cloned_database, "warn", utc_now()) == (0, 1)
    assert warnings_of(cloned_database) == []

    # Warned before it became the only owner: the deletion still refuses it.
    set_activity(cloned_database, owner, "900 days", warned="40 days")
    assert run_workflow(cloned_database, "delete", utc_now()) == (0, 1)
    assert status_of(cloned_database, owner) == "active"
    assert deletion_jobs(cloned_database) == 0


def test_an_account_warned_thirty_days_ago_and_still_inactive_is_deleted_as_on_request(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    set_activity(cloned_database, account_id, "800 days", warned="31 days")
    owner_query(
        cloned_database,
        "INSERT INTO sessions (id, account_id, token_hash, transport, expires_at) VALUES"  # noqa: S608
        f" (gen_random_uuid(), '{account_id}', decode(repeat('ab', 32), 'hex'), 'cookie',"
        " now() + interval '1 day')",
    )

    assert run_workflow(cloned_database, "delete", utc_now()) == (1, 0)

    assert status_of(cloned_database, account_id) == "being_deleted"
    assert count(cloned_database, "sessions") == 0
    assert deletion_jobs(cloned_database) == 1
    # The request is on record, by the system, with no detail.
    assert owner_query(
        cloned_database,
        "SELECT actor_type, actor_id, target_id, details FROM audit_events"
        " WHERE action = 'account.deletion_requested'",
    ) == [("system", None, uuid.UUID(account_id), {})]
    # Again: the account is blocked, nothing more is queued.
    assert run_workflow(cloned_database, "delete", utc_now()) == (0, 0)
    assert deletion_jobs(cloned_database) == 1


def test_an_account_warned_less_than_thirty_days_ago_is_left_alone(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    set_activity(cloned_database, account_id, "800 days", warned="29 days")

    assert run_workflow(cloned_database, "delete", utc_now()) == (0, 0)

    assert status_of(cloned_database, account_id) == "active"
    assert deletion_jobs(cloned_database) == 0


def test_signing_in_records_the_activity_and_cancels_the_warning(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    set_activity(cloned_database, account_id, "800 days", warned="31 days")

    assert sign_in(api, address).status_code == 200  # noqa: PLR2004

    assert (
        scalar(
            cloned_database,
            f"SELECT inactivity_warned_at IS NULL AND last_active_at > now() - interval '1 minute'"  # noqa: S608
            f" FROM accounts WHERE id = '{account_id}'",
        )
        == "True"
    )
    assert run_workflow(cloned_database, "delete", utc_now()) == (0, 0)
    assert status_of(cloned_database, account_id) == "active"


def test_the_use_of_a_session_records_the_activity_at_most_once_a_day(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    add_personal_organization(cloned_database, account_id)
    assert sign_in(api, address).status_code == 200  # noqa: PLR2004
    stamp = f"SELECT last_active_at FROM accounts WHERE id = '{account_id}'"  # noqa: S608
    first = scalar(cloned_database, stamp)

    # Used again within the day: unchanged.
    assert api.get("/api/account").status_code == 200  # noqa: PLR2004
    assert scalar(cloned_database, stamp) == first

    # A day and a warning later: the use of the session writes the activity and cancels it.
    owner_query(
        cloned_database,
        "UPDATE accounts SET last_active_at = now() - interval '2 days',"  # noqa: S608
        f" inactivity_warned_at = now() - interval '1 day' WHERE id = '{account_id}'",
    )
    assert api.get("/api/account").status_code == 200  # noqa: PLR2004
    assert (
        scalar(
            cloned_database,
            f"SELECT inactivity_warned_at IS NULL AND last_active_at > now() - interval '1 minute'"  # noqa: S608
            f" FROM accounts WHERE id = '{account_id}'",
        )
        == "True"
    )


def test_an_account_warned_and_then_active_before_the_run_is_not_blocked(
    cloned_database: ClonedDatabase,
) -> None:
    # The selection saw it due; its person signed in before the transaction that blocks it.
    from foundation_auth.inactivity import NotDueForDeletion, block_inactive_account
    from foundation_auth.sign_in import Occasion

    from app.core.unit_of_work import unit_of_work

    account_id, _ = create_account(cloned_database)
    set_activity(cloned_database, account_id, "1 minute", warned=None)
    now = utc_now()

    async def block() -> object:
        engine = engine_for(cloned_database)
        try:
            async with unit_of_work(engine) as session:
                return await block_inactive_account(
                    session,
                    uuid.UUID(account_id),
                    now,
                    INACTIVITY_WARNING_DELAY,
                    Occasion(now, None),
                )
        finally:
            await engine.dispose()

    assert isinstance(asyncio.run(block()), NotDueForDeletion)
    assert status_of(cloned_database, account_id) == "active"
