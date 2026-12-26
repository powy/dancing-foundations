"""Deleting an account on a real database: blocked first, then completed by a task (C08, ADR-0072).

Each test works on its own copy of the migrated database. The route is driven with a test client;
the task's work (`complete_account_deletion`) is called directly, with the database it would find.
What is read back is read as the owner role.
"""

import asyncio
import uuid
from collections.abc import Iterator

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.account_deletion import (
    AccountAlreadyDeleted,
    AccountBlocked,
    AccountNotActive,
    AccountNotBeingDeleted,
    block_account_for_deletion,
    finalize_account_deletion,
)
from foundation_auth.passwords import PasswordHashParameters, hash_password
from foundation_auth.sign_in import Occasion
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession
from stalled_jobs import job_state, stalled_job, sweep

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.unit_of_work import unit_of_work
from app.main import create_app
from app.platform.accounts.api import (
    DELETE_ACCOUNT,
    DeleteAccountArguments,
    EmailContext,
    OutboxEmails,
)
from app.platform.audit.api import AuditAction, operation_has_event
from app.platform.tasks.api import TaskRun
from app.workflows.account_deletion import (
    ResumeArguments,
    complete_account_deletion,
    delete_account,
    give_up_deletion,
    resume_deletions,
)

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
PUBLIC_URL = "https://app.example.org"
SIGN_IN = "/api/auth/sign-in"
DELETE = "/api/account/delete"
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)


def new_id() -> str:
    return str(uuid.uuid4())  # noqa: TID251 - a test's own identifier


def settings_for(database: ClonedDatabase) -> Settings:
    return Settings(
        environment=Environment.TEST,
        database_url=SecretStr(database.application_url),
        public_url=PUBLIC_URL,
        enabled_locales=("en", "fr"),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
    )


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with TestClient(create_app(settings_for(cloned_database)), headers=CSRF_PROOF) as client:
        yield client


def create_account(database: ClonedDatabase) -> tuple[str, str]:
    """An active account with a password, a profile, settings and an accepted terms version."""
    account_id, method_id, address = new_id(), new_id(), f"person-{new_id()}@example.org"
    owner_query(
        database,
        "INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{address}', now())",
    )
    owner_query(
        database,
        "INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" ('{method_id}', '{account_id}', 'local', '{account_id}')",
    )
    owner_query(
        database,
        "INSERT INTO credentials (sign_in_method_id, password_hash) VALUES"  # noqa: S608
        f" ('{method_id}', '{hash_password(CHEAP, PASSPHRASE)}')",
    )
    owner_query(
        database,
        f"INSERT INTO profiles (account_id, display_name) VALUES ('{account_id}', 'Ada')",  # noqa: S608
    )
    owner_query(
        database,
        "INSERT INTO account_settings (account_id, version, document) VALUES"  # noqa: S608
        f" ('{account_id}', 1, '{{\"theme\": \"dark\"}}')",
    )
    owner_query(
        database,
        f"INSERT INTO terms_acceptances (account_id, version) VALUES ('{account_id}', '2026-12')",  # noqa: S608
    )
    return account_id, address


def add_membership(database: ClonedDatabase, organization: str, account: str, role: str) -> None:
    owner_query(
        database,
        "INSERT INTO memberships (id, organization_id, account_id, role, created_at) VALUES"  # noqa: S608
        f" ('{new_id()}', '{organization}', '{account}', '{role}', clock_timestamp())",
    )


def add_personal_organization(database: ClonedDatabase, account_id: str) -> str:
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, is_personal, personal_account_id) VALUES"  # noqa: S608
        f" ('{organization_id}', true, '{account_id}')",
    )
    add_membership(database, organization_id, account_id, "owner")
    return organization_id


def team_organization(database: ClonedDatabase, members: list[tuple[str, str]]) -> str:
    """A team organization with these (account, role) memberships, the first joined first."""
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, is_personal, name) VALUES"  # noqa: S608
        f" ('{organization_id}', false, 'Acme')",
    )
    for account_id, role in members:
        add_membership(database, organization_id, account_id, role)
    return organization_id


def add_account_file(database: ClonedDatabase, organization_id: str, account_id: str) -> None:
    file_id = new_id()
    owner_query(
        database,
        "INSERT INTO files (id, organization_id, purpose, account_id, storage_key, display_name)"  # noqa: S608
        f" VALUES ('{file_id}', '{organization_id}', 'export', '{account_id}',"
        f" 'account/{account_id}/{file_id}', 'export.zip')",
    )


def add_item(database: ClonedDatabase, organization_id: str, account_id: str) -> None:
    owner_query(
        database,
        "INSERT INTO items (id, organization_id, created_by, title) VALUES"  # noqa: S608
        f" ('{new_id()}', '{organization_id}', '{account_id}', 'An item')",
    )


def scalar(database: ClonedDatabase, statement: str) -> str:
    ((value,),) = owner_query(database, statement)
    return str(value)


def count(database: ClonedDatabase, table: str, where: str = "true") -> int:
    return int(scalar(database, f"SELECT count(*) FROM {table} WHERE {where}"))  # noqa: S608


def status_of(database: ClonedDatabase, account_id: str) -> str:
    return scalar(database, f"SELECT status FROM accounts WHERE id = '{account_id}'")  # noqa: S608


def sign_in(api: TestClient, address: str) -> httpx.Response:
    response: httpx.Response = api.post(SIGN_IN, json={"email": address, "password": PASSPHRASE})
    return response


def add_session(database: ClonedDatabase, account_id: str, token_byte: str) -> None:
    owner_query(
        database,
        "INSERT INTO sessions (id, account_id, token_hash, transport, expires_at)"  # noqa: S608
        f" VALUES (gen_random_uuid(), '{account_id}', decode(repeat('{token_byte}', 32), 'hex'),"
        " 'cookie', now() + interval '1 day')",
    )


def add_reset_token(database: ClonedDatabase, account_id: str, address: str) -> None:
    owner_query(
        database,
        "INSERT INTO auth_tokens (id, purpose, token_hash, account_id, email, language,"  # noqa: S608
        " expires_at) VALUES (gen_random_uuid(), 'password_reset', decode(repeat('cd', 32), 'hex'),"
        f" '{account_id}', '{address}', 'en', now() + interval '1 hour')",
    )


def run_block(database: ClonedDatabase, account_id: str) -> object:
    async def block() -> object:
        engine = engine_for(database)
        try:
            async with unit_of_work(engine) as session:
                return await block_account_for_deletion(
                    session, uuid.UUID(account_id), Occasion(utc_now(), None)
                )
        finally:
            await engine.dispose()

    return asyncio.run(block())


@pytest.mark.req("CASE-AUTH-023")
def test_blocking_ends_the_sessions_and_links_and_refuses_the_password(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    other_id, _ = create_account(cloned_database)
    add_session(cloned_database, account_id, "ab")
    add_session(cloned_database, other_id, "ef")
    add_reset_token(cloned_database, account_id, address)

    outcome = run_block(cloned_database, account_id)

    assert outcome == AccountBlocked(uuid.UUID(account_id))
    assert status_of(cloned_database, account_id) == "being_deleted"
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 0
    assert count(cloned_database, "auth_tokens", f"account_id = '{account_id}'") == 0
    assert count(cloned_database, "sessions", f"account_id = '{other_id}'") == 1
    assert status_of(cloned_database, other_id) == "active"
    assert count(cloned_database, "auth_events", "action = 'auth.account_deletion_started'") == 1
    # The right password signs nobody in, and says no more than a wrong one.
    refused = sign_in(api, address)
    assert refused.status_code == 401
    assert "set-cookie" not in refused.headers
    assert run_block(cloned_database, account_id) == AccountNotActive()
    assert count(cloned_database, "auth_events", "action = 'auth.account_deletion_started'") == 1


@pytest.mark.req("CASE-AUTH-025")
def test_the_route_blocks_the_account_first_and_queues_the_completion(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    other_id, other_address = create_account(cloned_database)
    assert sign_in(api, address).status_code == 200

    response = api.post(DELETE, json={"language": "fr"})

    assert response.status_code == 202
    assert response.content == b""
    assert response.headers["cache-control"] == "no-store"
    assert "session=;" in response.headers["set-cookie"]
    assert status_of(cloned_database, account_id) == "being_deleted"
    assert status_of(cloned_database, other_id) == "active"
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 0
    # The session is gone, and the account cannot come back with its password.
    assert api.get("/api/account").status_code == 401
    assert sign_in(api, address).status_code == 401
    jobs = owner_query(
        cloned_database,
        "SELECT args::text FROM procrastinate_jobs WHERE task_name = 'platform.accounts.delete_account'",
    )
    assert len(jobs) == 1
    assert account_id in str(jobs[0][0])
    assert '"fr"' in str(jobs[0][0]).replace(" ", "")
    ((action, actor, target, operation),) = owner_query(
        cloned_database,
        "SELECT action, actor_id::text, target_id::text, operation_id::text FROM audit_events"
        " WHERE action = 'account.deletion_requested'",
    )
    assert (action, actor, target) == ("account.deletion_requested", account_id, account_id)
    assert str(operation) in str(jobs[0][0])
    assert sign_in(api, other_address).status_code == 200


@pytest.mark.req("CASE-AUTH-025")
def test_an_old_proof_of_identity_is_refused_and_nothing_changes(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    add_personal_organization(cloned_database, account_id)
    assert sign_in(api, address).status_code == 200
    owner_query(
        cloned_database,
        "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )

    response = api.post(DELETE, json={})

    assert response.status_code == 403
    assert response.json()["code"] == "reauthentication_required"
    assert status_of(cloned_database, account_id) == "active"
    assert count(cloned_database, "procrastinate_jobs") == 0
    assert api.get("/api/account").status_code == 200


@pytest.mark.req("CASE-AUTH-025")
def test_the_only_owner_of_a_team_with_other_members_is_refused_and_keeps_the_account(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    add_personal_organization(cloned_database, account_id)
    other_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(account_id, "owner"), (other_id, "member")]
    )
    assert sign_in(api, address).status_code == 200

    response = api.post(DELETE, json={})

    assert response.status_code == 409
    assert response.json()["code"] == "conflict"
    assert status_of(cloned_database, account_id) == "active"
    assert count(cloned_database, "procrastinate_jobs") == 0
    assert count(cloned_database, "audit_events") == 0
    assert api.get("/api/account").status_code == 200

    # Another owner is named: the deletion is then accepted.
    owner_query(
        cloned_database,
        f"UPDATE memberships SET role = 'owner' WHERE organization_id = '{organization_id}'"  # noqa: S608
        f" AND account_id = '{other_id}'",
    )
    assert api.post(DELETE, json={}).status_code == 202


@pytest.mark.req("CASE-AUTH-025")
def test_a_language_the_application_does_not_offer_is_refused_before_anything_is_written(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    assert sign_in(api, address).status_code == 200

    response = api.post(DELETE, json={"language": "de"})

    assert response.status_code == 422
    assert status_of(cloned_database, account_id) == "active"


@pytest.mark.req("CASE-AUTH-025")
def test_the_deletion_is_not_accepted_without_a_public_address_to_confirm_from(
    cloned_database: ClonedDatabase,
) -> None:
    settings = settings_for(cloned_database).model_copy(update={"public_url": None})
    account_id, address = create_account(cloned_database)
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        assert sign_in(client, address).status_code == 200

        response = client.post(DELETE, json={})

    assert response.status_code == 503
    assert status_of(cloned_database, account_id) == "active"


def arguments_for(account_id: str, operation_id: str | None = None) -> DeleteAccountArguments:
    return DeleteAccountArguments(
        account_id=uuid.UUID(account_id),
        operation_id=uuid.UUID(operation_id or new_id()),
        language="en",
    )


def run_task(database: ClonedDatabase, arguments: DeleteAccountArguments) -> None:
    async def run() -> None:
        engine = engine_for(database)
        try:
            await complete_account_deletion(engine, settings_for(database), arguments)
        finally:
            await engine.dispose()

    asyncio.run(run())


def rows_of_account(database: ClonedDatabase, account_id: str) -> dict[str, int]:
    return {
        "sign_in_methods": count(database, "sign_in_methods", f"account_id = '{account_id}'"),
        "credentials": count(
            database,
            "credentials",
            "sign_in_method_id IN (SELECT id FROM sign_in_methods"  # noqa: S608
            f" WHERE account_id = '{account_id}')",
        ),
        "profiles": count(database, "profiles", f"account_id = '{account_id}'"),
        "account_settings": count(database, "account_settings", f"account_id = '{account_id}'"),
        "terms_acceptances": count(database, "terms_acceptances", f"account_id = '{account_id}'"),
        "memberships": count(database, "memberships", f"account_id = '{account_id}'"),
    }


@pytest.mark.req("CASE-HOOKS-008")
def test_the_task_deletes_the_mark_of_an_undeliverable_address(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, address = create_account(cloned_database)
    other_id, other_address = create_account(cloned_database)
    add_personal_organization(cloned_database, account_id)
    for mark_owner, mark_address in ((account_id, address), (other_id, other_address)):
        owner_query(
            cloned_database,
            "INSERT INTO email_deliverability (account_id, address, reason, marked_at)"  # noqa: S608
            f" VALUES ('{mark_owner}', '{mark_address}', 'bounced', now())",
        )
    run_block(cloned_database, account_id)

    run_task(cloned_database, arguments_for(account_id))

    assert count(cloned_database, "email_deliverability", f"account_id = '{account_id}'") == 0
    assert count(cloned_database, "email_deliverability", f"account_id = '{other_id}'") == 1


@pytest.mark.req("CASE-AUTH-026")
def test_the_task_deletes_what_is_the_account_s_alone_and_leaves_the_rest(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, address = create_account(cloned_database)
    friend_id, _ = create_account(cloned_database)
    second_owner_id, _ = create_account(cloned_database)
    personal = add_personal_organization(cloned_database, account_id)
    friend_personal = add_personal_organization(cloned_database, friend_id)
    alone = team_organization(cloned_database, [(account_id, "owner")])
    shared = team_organization(cloned_database, [(friend_id, "owner"), (account_id, "member")])
    co_owned = team_organization(
        cloned_database, [(account_id, "owner"), (second_owner_id, "owner")]
    )
    add_item(cloned_database, personal, account_id)
    add_item(cloned_database, alone, account_id)
    add_item(cloned_database, shared, account_id)
    owner_query(
        cloned_database,
        "INSERT INTO invitations (id, organization_id, email, role, token_hash, invited_by,"  # noqa: S608
        " language, expires_at) VALUES"
        f" (gen_random_uuid(), '{shared}', 'guest@example.org', 'member', decode(repeat('ab', 32),"
        f" 'hex'), '{account_id}', 'en', now() + interval '1 day')",
    )
    add_account_file(cloned_database, personal, account_id)
    owner_query(
        cloned_database,
        "INSERT INTO idempotency_keys (account_id, key, fingerprint, state) VALUES"  # noqa: S608
        f" ('{account_id}', gen_random_uuid(), repeat('a', 64), 'in_progress')",
    )
    run_block(cloned_database, account_id)
    operation_id = new_id()

    run_task(cloned_database, arguments_for(account_id, operation_id))

    # What was the account's alone is gone, with what the features held for it.
    for gone in (personal, alone):
        assert count(cloned_database, "organizations", f"id = '{gone}'") == 0
        assert count(cloned_database, "items", f"organization_id = '{gone}'") == 0
    # The others go on without it; its work there stays, and still points to its row.
    for kept in (friend_personal, shared, co_owned):
        assert count(cloned_database, "organizations", f"id = '{kept}'") == 1
    assert count(cloned_database, "items", f"organization_id = '{shared}'") == 1
    assert count(cloned_database, "memberships", f"organization_id = '{shared}'") == 1
    assert count(cloned_database, "memberships", f"organization_id = '{co_owned}'") == 1
    assert (
        scalar(
            cloned_database,
            f"SELECT role FROM memberships WHERE organization_id = '{co_owned}'",  # noqa: S608
        )
        == "owner"
    )
    assert (
        scalar(
            cloned_database,
            f"SELECT count(*) FROM invitations WHERE organization_id = '{shared}'"  # noqa: S608
            " AND revoked_at IS NOT NULL",
        )
        == "1"
    )
    # The account's own rows, and the package's.
    assert rows_of_account(cloned_database, account_id) == dict.fromkeys(
        rows_of_account(cloned_database, account_id), 0
    )
    ((status, email, deleted),) = owner_query(
        cloned_database,
        f"SELECT status, email, deleted_at IS NOT NULL FROM accounts WHERE id = '{account_id}'",  # noqa: S608
    )
    assert (status, email, deleted) == ("being_deleted", f"deleted-{account_id}@invalid", True)
    # One confirmation, to the address the account had, in the language given.
    mails = owner_query(
        cloned_database,
        f"SELECT subject FROM email_outbox WHERE recipient = '{address}'",  # noqa: S608
    )
    assert len(mails) == 1
    assert str(mails[0][0]).startswith("Your account at ")
    # The two events of the operation, and the objects of its files are queued for removal.
    assert count(cloned_database, "audit_events", f"operation_id = '{operation_id}'") == 1
    assert (
        scalar(
            cloned_database,
            f"SELECT action FROM audit_events WHERE operation_id = '{operation_id}'",  # noqa: S608
        )
        == "account.deletion_completed"
    )
    assert count(cloned_database, "files", f"account_id = '{account_id}'") == 0
    assert count(cloned_database, "idempotency_keys", f"account_id = '{account_id}'") == 0
    assert count(cloned_database, "audit_events", "action = 'organization.deleted'") == 2
    assert count(cloned_database, "audit_events", "action = 'membership.left'") == 2
    assert (
        count(
            cloned_database,
            "procrastinate_jobs",
            "task_name = 'platform.files.delete_account_objects'",
        )
        == 1
    )
    assert count(cloned_database, "auth_events", "action = 'auth.account_deleted'") == 1


@pytest.mark.req("CASE-AUTH-026")
def test_a_task_run_again_changes_nothing_and_sends_one_confirmation(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, address = create_account(cloned_database)
    add_personal_organization(cloned_database, account_id)
    run_block(cloned_database, account_id)
    arguments = arguments_for(account_id)

    run_task(cloned_database, arguments)
    first = (
        count(cloned_database, "email_outbox"),
        count(cloned_database, "audit_events"),
        count(cloned_database, "auth_events"),
    )
    run_task(cloned_database, arguments)

    assert (
        count(cloned_database, "email_outbox"),
        count(cloned_database, "audit_events"),
        count(cloned_database, "auth_events"),
    ) == first
    assert count(cloned_database, "email_outbox", f"recipient = '{address}'") == 1


@pytest.mark.req("CASE-AUTH-026")
def test_a_member_who_joined_after_the_request_becomes_owner_when_the_last_owner_goes(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    first_id, _ = create_account(cloned_database)
    later_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(account_id, "owner"), (first_id, "admin"), (later_id, "member")]
    )
    run_block(cloned_database, account_id)

    run_task(cloned_database, arguments_for(account_id))

    roles = {
        str(account): str(role)
        for account, role in owner_query(
            cloned_database,
            f"SELECT account_id::text, role FROM memberships WHERE organization_id = '{organization_id}'",  # noqa: S608
        )
    }
    assert roles == {first_id: "owner", later_id: "member"}
    ((actor_type, actor, target),) = owner_query(
        cloned_database,
        "SELECT actor_type, actor_id::text, target_id::text FROM audit_events"
        " WHERE action = 'membership.role_changed'",
    )
    assert (actor_type, actor, target) == ("system", None, first_id)
    # The record says what the role was, not what a member usually is.
    assert '"previous_role": "admin"' in scalar(
        cloned_database,
        "SELECT details::text FROM audit_events WHERE action = 'membership.role_changed'",
    )


@pytest.mark.req("CASE-AUTH-026")
def test_the_task_leaves_an_account_that_was_never_blocked_untouched(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    personal = add_personal_organization(cloned_database, account_id)

    with pytest.raises(RuntimeError, match="not being deleted"):
        run_task(cloned_database, arguments_for(account_id))

    # Refused before the first step: the account's organization, rows and sign-in stay.
    assert status_of(cloned_database, account_id) == "active"
    assert count(cloned_database, "organizations", f"id = '{personal}'") == 1
    assert rows_of_account(cloned_database, account_id)["profiles"] == 1
    assert rows_of_account(cloned_database, account_id)["sign_in_methods"] == 1


@pytest.mark.req("CASE-AUTH-024")
def test_finalizing_is_refused_for_an_account_that_is_not_being_deleted_and_done_once(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, address = create_account(cloned_database)
    emails = OutboxEmails(EmailContext(PUBLIC_URL, "Application", 0))

    async def finalize() -> object:
        engine = engine_for(cloned_database)
        try:
            async with unit_of_work(engine) as session:
                return await finalize_account_deletion(
                    session, emails, uuid.UUID(account_id), "fr", Occasion(utc_now(), None)
                )
        finally:
            await engine.dispose()

    assert asyncio.run(finalize()) == AccountNotBeingDeleted()
    assert count(cloned_database, "email_outbox") == 0

    run_block(cloned_database, account_id)
    asyncio.run(finalize())

    assert asyncio.run(finalize()) == AccountAlreadyDeleted()
    assert count(cloned_database, "email_outbox", f"recipient = '{address}'") == 1
    assert (
        scalar(
            cloned_database,
            f"SELECT email FROM accounts WHERE id = '{account_id}'",  # noqa: S608
        )
        == f"deleted-{account_id}@invalid"
    )
    assert (
        scalar(cloned_database, "SELECT count(*) FROM email_outbox WHERE subject LIKE 'Votre%'")  # noqa: S608
        == "1"
    )


async def failing_record(*_arguments: object) -> None:
    raise RuntimeError("the event cannot be written")


@pytest.mark.req("CASE-AUTH-025")
def test_an_event_that_cannot_be_written_leaves_the_account_active_and_nothing_queued(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, address = create_account(cloned_database)
    monkeypatch.setattr("app.platform.accounts.deletion_routes.record_event", failing_record)
    with TestClient(
        create_app(settings_for(cloned_database)), headers=CSRF_PROOF, raise_server_exceptions=False
    ) as client:
        assert sign_in(client, address).status_code == 200

        response = client.post(DELETE, json={})

        assert response.status_code == 500
    assert status_of(cloned_database, account_id) == "active"
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 1
    assert count(cloned_database, "procrastinate_jobs") == 0
    assert count(cloned_database, "audit_events") == 0


@pytest.mark.req("CASE-AUTH-026")
def test_a_completion_whose_event_cannot_be_written_keeps_the_last_step_undone(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, address = create_account(cloned_database)
    run_block(cloned_database, account_id)
    monkeypatch.setattr("app.workflows.account_deletion.record_event", failing_record)

    with pytest.raises(RuntimeError, match="cannot be written"):
        run_task(cloned_database, arguments_for(account_id))

    # The last step is one transaction: the profile, the address and the email are all kept.
    assert rows_of_account(cloned_database, account_id)["profiles"] == 1
    assert (
        scalar(
            cloned_database,
            f"SELECT email FROM accounts WHERE id = '{account_id}'",  # noqa: S608
        )
        == address
    )
    assert count(cloned_database, "email_outbox") == 0
    # And a run that can write goes on from there.
    monkeypatch.undo()
    run_task(cloned_database, arguments_for(account_id))
    assert count(cloned_database, "email_outbox", f"recipient = '{address}'") == 1


@pytest.mark.req("CASE-AUTH-026")
def test_a_deletion_whose_task_gave_up_is_queued_again_once_and_only_while_unfinished(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    stuck_id, _ = create_account(cloned_database)
    done_id, _ = create_account(cloned_database)
    active_id, _ = create_account(cloned_database)
    run_block(cloned_database, stuck_id)
    run_block(cloned_database, done_id)
    run_task(cloned_database, arguments_for(done_id))
    monkeypatch.setattr(
        "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
    )

    for _ in range(2):
        asyncio.run(resume_deletions(ResumeArguments(timestamp=0), TaskRun(1, False)))

    queued = owner_query(
        cloned_database,
        "SELECT args::text FROM procrastinate_jobs WHERE task_name = 'platform.accounts.delete_account'",
    )
    assert len(queued) == 1
    assert stuck_id in str(queued[0][0])
    assert active_id not in str(queued[0][0])


async def failing_completion(*_arguments: object) -> None:
    raise RuntimeError("the storage is away")


def run_handler(arguments: DeleteAccountArguments, *, last: bool) -> None:
    asyncio.run(delete_account(arguments, TaskRun(1, last)))


def failed_events(database: ClonedDatabase, operation_id: str) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT actor_id, organization_id, target_id, details::text FROM audit_events"  # noqa: S608
        f" WHERE action = 'account.deletion_failed' AND operation_id = '{operation_id}'",
    )


@pytest.mark.req("CASE-AUTH-038")
def test_a_task_that_gives_up_writes_its_failure_event_once_with_no_details(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    monkeypatch.setattr(
        "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
    )
    monkeypatch.setattr(
        "app.workflows.account_deletion.complete_account_deletion", failing_completion
    )
    operation_id = new_id()
    arguments = arguments_for(account_id, operation_id)

    with pytest.raises(RuntimeError, match="storage is away"):
        run_handler(arguments, last=True)

    ((actor, organization, target, details),) = failed_events(cloned_database, operation_id)
    assert (str(actor), organization, str(target)) == (account_id, None, account_id)
    assert details in (None, "{}")
    # The account stays blocked, for the periodic task to resume.
    assert status_of(cloned_database, account_id) == "being_deleted"


@pytest.mark.req("CASE-AUTH-038")
def test_a_failed_attempt_that_will_be_retried_writes_nothing(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    monkeypatch.setattr(
        "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
    )
    monkeypatch.setattr(
        "app.workflows.account_deletion.complete_account_deletion", failing_completion
    )

    with pytest.raises(RuntimeError, match="storage is away"):
        run_handler(arguments_for(account_id), last=False)

    assert count(cloned_database, "audit_events", "action = 'account.deletion_failed'") == 0


@pytest.mark.req("CASE-AUTH-038")
def test_a_deletion_already_completed_writes_no_failure_event(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    run_task(cloned_database, arguments_for(account_id))
    monkeypatch.setattr(
        "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
    )
    monkeypatch.setattr(
        "app.workflows.account_deletion.complete_account_deletion", failing_completion
    )

    with pytest.raises(RuntimeError, match="storage is away"):
        run_handler(arguments_for(account_id), last=True)

    assert count(cloned_database, "audit_events", "action = 'account.deletion_failed'") == 0


@pytest.mark.req("CASE-AUTH-038")
def test_a_failure_event_that_cannot_be_written_leaves_the_original_error(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    monkeypatch.setattr(
        "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
    )
    monkeypatch.setattr(
        "app.workflows.account_deletion.complete_account_deletion", failing_completion
    )
    monkeypatch.setattr("app.workflows.account_deletion.record_event", failing_record)

    with pytest.raises(RuntimeError, match="storage is away"):
        run_handler(arguments_for(account_id), last=True)

    assert count(cloned_database, "audit_events", "action = 'account.deletion_failed'") == 0


async def aborted_completion(*_arguments: object) -> None:
    raise asyncio.CancelledError


@pytest.mark.req("CASE-AUTH-038")
def test_an_aborted_last_attempt_writes_its_failure_event_and_stays_aborted(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    monkeypatch.setattr(
        "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
    )
    monkeypatch.setattr(
        "app.workflows.account_deletion.complete_account_deletion", aborted_completion
    )
    operation_id = new_id()

    with pytest.raises(asyncio.CancelledError):
        run_handler(arguments_for(account_id, operation_id), last=True)

    assert len(failed_events(cloned_database, operation_id)) == 1


@pytest.mark.req("CASE-AUTH-038")
def test_an_aborted_attempt_that_will_be_retried_writes_nothing(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The queue retries an aborted job while attempts remain (ADR-0211), so it has not given up.
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    monkeypatch.setattr(
        "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
    )
    monkeypatch.setattr(
        "app.workflows.account_deletion.complete_account_deletion", aborted_completion
    )

    with pytest.raises(asyncio.CancelledError):
        run_handler(arguments_for(account_id), last=False)

    assert count(cloned_database, "audit_events", "action = 'account.deletion_failed'") == 0


@pytest.mark.req("CASE-JOBS-005")
def test_a_deletion_stalled_on_its_last_attempt_writes_its_failure_event(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    operation_id = new_id()
    arguments = arguments_for(account_id, operation_id).model_dump(mode="json")

    sixth = stalled_job(cloned_database, DELETE_ACCOUNT.name, arguments, earlier_attempts=5)
    assert sweep(cloned_database, monkeypatch).retried == (sixth,)
    assert failed_events(cloned_database, operation_id) == []

    seventh = stalled_job(cloned_database, DELETE_ACCOUNT.name, arguments, earlier_attempts=6)
    assert sweep(cloned_database, monkeypatch).failed == (seventh,)
    assert job_state(cloned_database, seventh) == ("failed", 7)
    ((actor, organization, target, details),) = failed_events(cloned_database, operation_id)
    assert (str(actor), organization, str(target)) == (account_id, None, account_id)
    assert details == "{}"
    assert status_of(cloned_database, account_id) == "being_deleted"


@pytest.mark.req("CASE-AUTH-038")
def test_a_worker_that_dies_after_giving_a_deletion_up_leaves_one_failure_event(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    operation_id = new_id()
    arguments = arguments_for(account_id, operation_id)
    with monkeypatch.context() as patched:
        patched.setattr(
            "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
        )
        patched.setattr(
            "app.workflows.account_deletion.complete_account_deletion", aborted_completion
        )
        with pytest.raises(asyncio.CancelledError):
            run_handler(arguments, last=True)
    stalled_job(
        cloned_database,
        DELETE_ACCOUNT.name,
        arguments.model_dump(mode="json"),
        earlier_attempts=6,
    )

    assert len(sweep(cloned_database, monkeypatch).failed) == 1

    assert len(failed_events(cloned_database, operation_id)) == 1


@pytest.mark.req("CASE-JOBS-005")
def test_a_stalled_deletion_whose_event_cannot_be_written_is_given_up_by_the_next_sweep(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    operation_id = new_id()
    arguments = arguments_for(account_id, operation_id).model_dump(mode="json")
    job_id = stalled_job(cloned_database, DELETE_ACCOUNT.name, arguments, earlier_attempts=6)

    with monkeypatch.context() as patched:
        patched.setattr("app.workflows.account_deletion.record_event", failing_record)
        outcome = sweep(cloned_database, monkeypatch)
    assert (outcome.retried, outcome.failed) == ((), ())
    assert job_state(cloned_database, job_id) == ("doing", 6)
    assert failed_events(cloned_database, operation_id) == []

    assert sweep(cloned_database, monkeypatch).failed == (job_id,)
    assert job_state(cloned_database, job_id) == ("failed", 7)
    assert len(failed_events(cloned_database, operation_id)) == 1


@pytest.mark.req("CASE-AUTH-038")
def test_two_give_ups_of_one_deletion_at_the_same_time_write_one_failure_event(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two sweeps can overlap, and a worker thought dead can still be giving up by itself.
    account_id, _ = create_account(cloned_database)
    run_block(cloned_database, account_id)
    operation_id = new_id()
    arguments = arguments_for(account_id, operation_id)
    monkeypatch.setattr(
        "app.workflows.account_deletion.load_settings", lambda: settings_for(cloned_database)
    )

    async def slow_check(
        session: AsyncSession,
        action: AuditAction,
        organization_id: uuid.UUID | None,
        operation: uuid.UUID,
    ) -> bool:
        found = await operation_has_event(session, action, organization_id, operation)
        await asyncio.sleep(0.5)  # long enough for the other one to read too, were it not waiting
        return found

    monkeypatch.setattr("app.workflows.account_deletion.operation_has_event", slow_check)

    async def both() -> None:
        await asyncio.gather(give_up_deletion(arguments), give_up_deletion(arguments))

    asyncio.run(both())

    assert len(failed_events(cloned_database, operation_id)) == 1
