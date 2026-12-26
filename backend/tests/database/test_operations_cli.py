# ruff: noqa: S608 - the SQL of these tests is built from identifiers the tests generate
"""The operations command line on a real database (ADR-0074, ADR-0077).

Each test works on its own copy of the migrated database, as the application role; what is read
back is read as the owner role. The commands are called as `main` calls them, with the settings
of the environment, so what is proved is what an operator runs.
"""

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable

import pytest
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Environment, Settings
from app.core.identifiers import new_identifier
from app.core.operator import OperatorContext
from app.diagnostics import build_report
from app.operations import accounts, jobs, organizations
from app.operations.cli import main
from app.operations.result import CommandResult, render

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

CONTEXT = OperatorContext("ana.martin", Environment.TEST, "a user asked for it")
DELETE_TASK = "platform.accounts.delete_account"
EMAIL_TASK = "platform.email.send"


def new_id() -> str:
    return str(new_identifier())  # noqa: TID251 - a test's own identifier


def create_account(database: ClonedDatabase, status: str = "active") -> str:
    account_id = new_id()
    owner_query(
        database,
        "INSERT INTO accounts (id, status, email, email_verified_at) VALUES"
        f" ('{account_id}', '{status}', 'alice-{account_id}@example.org', now())",
    )
    return account_id


def add_sign_in_method(
    database: ClonedDatabase, account_id: str, issuer: str, password_hash: str | None = None
) -> None:
    """A way to sign in; the `local` one can be used only once it has a `password_hash`."""
    method_id = new_id()
    subject = account_id if issuer == "local" else f"subject-secret-{method_id}"
    owner_query(
        database,
        "INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"
        f" ('{method_id}', '{account_id}', '{issuer}', '{subject}')",
    )
    if password_hash is not None:
        owner_query(
            database,
            "INSERT INTO credentials (sign_in_method_id, password_hash) VALUES"
            f" ('{method_id}', '{password_hash}')",
        )


def create_session(database: ClonedDatabase, account_id: str) -> None:
    owner_query(
        database,
        "INSERT INTO sessions (id, account_id, token_hash, transport, aal, expires_at)"
        f" VALUES ('{new_id()}', '{account_id}', decode(md5('{new_id()}') || md5('{new_id()}'), 'hex'), 'cookie', 1,"
        " now() + interval '1 hour')",
    )


def create_team(database: ClonedDatabase, owner_id: str) -> str:
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, name, is_personal) VALUES"
        f" ('{organization_id}', 'Team', false)",
    )
    owner_query(
        database,
        "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"
        f" ('{new_id()}', '{organization_id}', '{owner_id}', 'owner')",
    )
    return organization_id


def create_invitation(
    database: ClonedDatabase, organization_id: str, sender_id: str, closed_as: str | None = None
) -> str:
    """An invitation the account sent, open unless `closed_as` names the time that closed it."""
    invitation_id = new_id()
    owner_query(
        database,
        "INSERT INTO invitations (id, organization_id, email, role, token_hash, invited_by,"
        " language, expires_at, accepted_at, revoked_at) VALUES"
        f" ('{invitation_id}', '{organization_id}', 'guest-{invitation_id}@example.org', 'member',"
        f" decode(md5('{new_id()}') || md5('{new_id()}'), 'hex'), '{sender_id}', 'en',"
        f" now() + interval '7 days', {'now()' if closed_as == 'accepted_at' else 'NULL'},"
        f" {'now()' if closed_as == 'revoked_at' else 'NULL'})",
    )
    return invitation_id


def revoked_invitations(database: ClonedDatabase) -> set[str]:
    rows = owner_query(database, "SELECT id FROM invitations WHERE revoked_at IS NOT NULL")
    return {str(identifier) for (identifier,) in rows}


def status_of(database: ClonedDatabase, account_id: str) -> str:
    ((status,),) = owner_query(
        database,
        f"SELECT status FROM accounts WHERE id = '{account_id}'",
    )
    return str(status)


def events(database: ClonedDatabase, action: str) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT actor_type, actor_id::text, target_id::text, details::text FROM audit_events"
        f" WHERE action = '{action}'",
    )


def run[Result](
    database: ClonedDatabase, command: Callable[[AsyncEngine], Awaitable[Result]]
) -> Result:
    """Run one command's coroutine function on a fresh engine of the application role."""

    async def go() -> Result:
        engine = engine_for(database)
        try:
            return await command(engine)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_blocking_an_account_deletes_its_sessions_and_writes_its_event(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database)
    other_id = create_account(cloned_database)
    create_session(cloned_database, account_id)
    create_session(cloned_database, other_id)

    result = run(
        cloned_database,
        lambda engine: accounts.block(engine, uuid.UUID(account_id), CONTEXT, dry_run=False),
    )

    assert result.exit_code == 0
    assert status_of(cloned_database, account_id) == "blocked"
    assert status_of(cloned_database, other_id) == "active"
    assert (
        owner_query(cloned_database, f"SELECT 1 FROM sessions WHERE account_id = '{account_id}'")
        == []
    )
    assert len(owner_query(cloned_database, "SELECT 1 FROM sessions")) == 1
    ((actor_type, actor_id, target_id, details),) = events(cloned_database, "ops.account_blocked")
    assert (actor_type, actor_id, target_id) == ("operator", None, account_id)
    assert json.loads(str(details)) == {
        "operator": "ana.martin",
        "identity": "declared",
        "environment": "test",
        "reason": "a user asked for it",
    }


def test_a_preview_changes_nothing_and_writes_no_event(cloned_database: ClonedDatabase) -> None:
    account_id = create_account(cloned_database)
    create_session(cloned_database, account_id)

    result = run(
        cloned_database,
        lambda engine: accounts.block(engine, uuid.UUID(account_id), CONTEXT, dry_run=True),
    )

    assert result.exit_code == 0
    assert result.lines[0].startswith("would block")
    assert status_of(cloned_database, account_id) == "active"
    assert len(owner_query(cloned_database, "SELECT 1 FROM sessions")) == 1
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []


def test_a_blocked_account_is_unblocked_but_one_being_deleted_never_is(
    cloned_database: ClonedDatabase,
) -> None:
    blocked_id = create_account(cloned_database, "blocked")
    deleting_id = create_account(cloned_database, "being_deleted")

    unblocked = run(
        cloned_database,
        lambda engine: accounts.unblock(engine, uuid.UUID(blocked_id), CONTEXT, dry_run=False),
    )
    refused = run(
        cloned_database,
        lambda engine: accounts.unblock(engine, uuid.UUID(deleting_id), CONTEXT, dry_run=False),
    )

    assert unblocked.exit_code == 0
    assert status_of(cloned_database, blocked_id) == "active"
    assert refused.exit_code == 1
    assert status_of(cloned_database, deleting_id) == "being_deleted"
    assert len(events(cloned_database, "ops.account_unblocked")) == 1


def test_blocking_an_account_that_is_not_active_or_does_not_exist_is_refused_and_writes_nothing(
    cloned_database: ClonedDatabase,
) -> None:
    deleting_id = create_account(cloned_database, "being_deleted")

    wrong_status = run(
        cloned_database,
        lambda engine: accounts.block(engine, uuid.UUID(deleting_id), CONTEXT, dry_run=False),
    )
    unknown = run(
        cloned_database,
        lambda engine: accounts.block(engine, new_identifier(), CONTEXT, dry_run=False),
    )

    assert (wrong_status.exit_code, unknown.exit_code) == (1, 1)
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []


def test_revoking_the_sessions_keeps_the_account_active(cloned_database: ClonedDatabase) -> None:
    account_id = create_account(cloned_database)
    create_session(cloned_database, account_id)
    create_session(cloned_database, account_id)

    result = run(
        cloned_database,
        lambda engine: accounts.revoke(engine, uuid.UUID(account_id), CONTEXT, dry_run=False),
    )

    assert result.exit_code == 0
    assert result.document["sessions_removed"] == 2
    assert status_of(cloned_database, account_id) == "active"
    assert len(events(cloned_database, "ops.sessions_revoked")) == 1


def test_starting_a_deletion_blocks_the_account_and_queues_the_task_with_its_event(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database)

    result = run(
        cloned_database,
        lambda engine: accounts.start_deletion(
            engine,
            uuid.UUID(account_id),
            CONTEXT,
            language="en",
            public_url_is_set=True,
            dry_run=False,
        ),
    )

    assert result.exit_code == 0
    assert status_of(cloned_database, account_id) == "being_deleted"
    jobs_queued = owner_query(
        cloned_database,
        f"SELECT args::text FROM procrastinate_jobs WHERE task_name = '{DELETE_TASK}'",
    )
    assert len(jobs_queued) == 1
    ((_, _, _, _),) = events(cloned_database, "ops.account_deletion_started")
    ((operation,),) = owner_query(
        cloned_database,
        "SELECT operation_id::text FROM audit_events WHERE action = 'ops.account_deletion_started'",
    )
    assert str(operation) in str(jobs_queued[0][0])


def test_a_deletion_without_a_public_address_or_of_a_sole_owner_is_refused_before_any_write(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id = create_account(cloned_database)
    member_id = create_account(cloned_database)
    organization_id = new_id()
    owner_query(
        cloned_database,
        "INSERT INTO organizations (id, name, is_personal) VALUES"
        f" ('{organization_id}', 'Team', false)",
    )
    for account, role in ((owner_id, "owner"), (member_id, "member")):
        owner_query(
            cloned_database,
            "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"
            f" ('{new_id()}', '{organization_id}', '{account}', '{role}')",
        )

    def start(account: str, *, public_url_is_set: bool) -> CommandResult:
        return run(
            cloned_database,
            lambda engine: accounts.start_deletion(
                engine,
                uuid.UUID(account),
                CONTEXT,
                language="en",
                public_url_is_set=public_url_is_set,
                dry_run=False,
            ),
        )

    no_url = start(member_id, public_url_is_set=False)
    sole_owner = start(owner_id, public_url_is_set=True)

    assert (no_url.exit_code, sole_owner.exit_code) == (1, 1)
    assert organization_id in sole_owner.lines[0]
    assert status_of(cloned_database, owner_id) == "active"
    assert status_of(cloned_database, member_id) == "active"
    assert owner_query(cloned_database, "SELECT 1 FROM procrastinate_jobs") == []
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []


def test_finding_an_account_masks_its_address(cloned_database: ClonedDatabase) -> None:
    account_id = create_account(cloned_database)

    by_id = run(
        cloned_database,
        lambda engine: accounts.find(engine, account_id=uuid.UUID(account_id), address=None),
    )
    by_address = run(
        cloned_database,
        lambda engine: accounts.find(
            engine, account_id=None, address=f"Alice-{account_id}@example.org"
        ),
    )

    assert by_id.document["account"]["email"] == "a***@example.org"
    assert by_address.document["account"]["id"] == uuid.UUID(account_id)
    assert "alice-" not in json.dumps(by_id.document, default=str)


def test_finding_an_account_with_a_password_names_the_password_and_never_its_hash(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database)
    add_sign_in_method(cloned_database, account_id, "local", "$argon2id$hash-secret")

    found = run(
        cloned_database,
        lambda engine: accounts.find(engine, account_id=uuid.UUID(account_id), address=None),
    )

    assert found.document["account"]["sign_in_methods"] == [{"kind": "password", "issuer": None}]
    assert found.lines[1] == "  sign-in methods: password"
    assert "hash-secret" not in render(found, as_json=True) + render(found, as_json=False)


def test_finding_a_blocked_account_names_each_provider_linked_to_it_and_never_a_subject(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database, "blocked")
    other_id = create_account(cloned_database)
    # The same provider twice: the person's own account there, and one an attacker linked.
    for issuer in ("https://idp.example.org", "https://idp.example.org", "https://other.example"):
        add_sign_in_method(cloned_database, account_id, issuer)
    add_sign_in_method(cloned_database, account_id, "local", "$argon2id$hash-secret")
    add_sign_in_method(cloned_database, other_id, "https://not-theirs.example")

    found = run(
        cloned_database,
        lambda engine: accounts.find(
            engine, account_id=None, address=f"alice-{account_id}@example.org"
        ),
    )

    assert found.document["account"]["sign_in_methods"] == [
        {"kind": "provider", "issuer": "https://idp.example.org"},
        {"kind": "provider", "issuer": "https://idp.example.org"},
        {"kind": "provider", "issuer": "https://other.example"},
        {"kind": "password", "issuer": None},
    ]
    assert found.lines[1] == (
        "  sign-in methods: https://idp.example.org, https://idp.example.org,"
        " https://other.example, password"
    )
    assert "subject-secret" not in render(found, as_json=True) + render(found, as_json=False)


def test_finding_an_account_with_no_usable_sign_in_method_says_none(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database)
    add_sign_in_method(cloned_database, account_id, "local")

    found = run(
        cloned_database,
        lambda engine: accounts.find(engine, account_id=uuid.UUID(account_id), address=None),
    )

    assert found.document["account"]["sign_in_methods"] == []
    assert found.lines[1] == "  sign-in methods: none"


def test_the_members_of_an_organization_come_owners_first_with_masked_addresses(
    cloned_database: ClonedDatabase,
) -> None:
    member_id = create_account(cloned_database)
    owner_id = create_account(cloned_database)
    organization_id = new_id()
    owner_query(
        cloned_database,
        "INSERT INTO organizations (id, name, is_personal) VALUES"
        f" ('{organization_id}', 'Team', false)",
    )
    for account, role in ((member_id, "member"), (owner_id, "owner")):
        owner_query(
            cloned_database,
            "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"
            f" ('{new_id()}', '{organization_id}', '{account}', '{role}')",
        )

    result = run(
        cloned_database,
        lambda engine: organizations.members(engine, uuid.UUID(organization_id)),
    )
    unknown = run(cloned_database, lambda engine: organizations.members(engine, new_identifier()))

    roles = [member["role"] for member in result.document["organization"]["members"]]
    assert roles == ["owner", "member"]
    assert "a***@example.org" in result.lines[1]
    assert "alice-" not in " ".join(result.lines)
    assert unknown.exit_code == 1


def add_job(database: ClonedDatabase, status: str, task: str = DELETE_TASK) -> int:
    ((job_id,),) = owner_query(
        database,
        "INSERT INTO procrastinate_jobs (queue_name, task_name, status, args, scheduled_at)"
        f" VALUES ('default', '{task}', '{status}', '{{\"account_id\": \"x\"}}', now())"
        " RETURNING id",
    )
    return int(str(job_id))


def test_a_failed_job_is_listed_shown_without_its_values_and_retried_with_its_request_written(
    cloned_database: ClonedDatabase,
) -> None:
    job_id = add_job(cloned_database, "failed")
    add_job(cloned_database, "todo")
    database_url = cloned_database.application_url

    listed = run(
        cloned_database,
        lambda engine: jobs.list_failed_or_stalled(engine, failed=True, stalled=True, limit=10),
    )
    shown = run(cloned_database, lambda engine: jobs.show(engine, job_id))
    retried = run(
        cloned_database,
        lambda engine: jobs.retry(engine, database_url, job_id, CONTEXT, dry_run=False),
    )

    assert [job["id"] for job in listed.document["jobs"]] == [str(job_id)]
    assert shown.document["job"]["status"] == "failed"
    assert shown.document["job"]["argument_names"] == ["account_id"]
    assert '"x"' not in json.dumps(shown.document, default=str)
    assert retried.exit_code == 0
    assert retried.document["result"] == "queued again"
    assert retried.lines[0].startswith(f"job {job_id} queued again, not done yet")
    assert "second email" in json.dumps(retried.document, default=str)
    ((status,),) = owner_query(
        cloned_database,
        f"SELECT status::text FROM procrastinate_jobs WHERE id = {job_id}",
    )
    assert status == "todo"
    ((_, _, _, details),) = events(cloned_database, "ops.job_retry_requested")
    assert json.loads(str(details))["job_id"] == job_id


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_failed_email_is_not_retried_and_the_command_says_why(
    cloned_database: ClonedDatabase,
    dry_run: bool,  # noqa: FBT001 - a test's parameter
) -> None:
    job_id = add_job(cloned_database, "failed", EMAIL_TASK)
    database_url = cloned_database.application_url

    result = run(
        cloned_database,
        lambda engine: jobs.retry(engine, database_url, job_id, CONTEXT, dry_run=dry_run),
    )

    assert result.exit_code == 1
    assert "a failed email cannot be sent again" in str(result.document["error"])
    assert owner_query(cloned_database, "SELECT status::text FROM procrastinate_jobs") == [
        ("failed",)
    ]
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []


def test_a_job_that_is_not_failed_or_stalled_is_not_retried_and_leaves_no_event(
    cloned_database: ClonedDatabase,
) -> None:
    waiting_id = add_job(cloned_database, "todo")
    database_url = cloned_database.application_url

    result = run(
        cloned_database,
        lambda engine: jobs.retry(engine, database_url, waiting_id, CONTEXT, dry_run=False),
    )

    assert result.exit_code == 1
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []


def test_a_waiting_job_is_canceled_and_a_failed_one_is_not(cloned_database: ClonedDatabase) -> None:
    waiting_id = add_job(cloned_database, "todo")
    failed_id = add_job(cloned_database, "failed")
    database_url = cloned_database.application_url

    canceled = run(
        cloned_database,
        lambda engine: jobs.cancel(engine, database_url, waiting_id, CONTEXT, dry_run=False),
    )
    refused = run(
        cloned_database,
        lambda engine: jobs.cancel(engine, database_url, failed_id, CONTEXT, dry_run=False),
    )

    assert (canceled.exit_code, refused.exit_code) == (0, 1)
    assert canceled.document["result"] == "cancel done"
    ((status,),) = owner_query(
        cloned_database,
        f"SELECT status::text FROM procrastinate_jobs WHERE id = {waiting_id}",
    )
    assert status == "cancelled"
    assert len(events(cloned_database, "ops.job_cancel_requested")) == 1


def test_a_running_job_of_a_dead_worker_is_stalled_and_one_of_a_live_worker_is_not(
    cloned_database: ClonedDatabase,
) -> None:
    ((dead,),) = owner_query(
        cloned_database,
        "INSERT INTO procrastinate_workers (last_heartbeat)"
        " VALUES (now() - interval '10 minutes') RETURNING id",
    )
    ((alive,),) = owner_query(
        cloned_database,
        "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now()) RETURNING id",
    )
    stalled_id = add_job(cloned_database, "doing")
    live_id = add_job(cloned_database, "doing")
    owner_query(
        cloned_database, f"UPDATE procrastinate_jobs SET worker_id = {dead} WHERE id = {stalled_id}"
    )
    owner_query(
        cloned_database, f"UPDATE procrastinate_jobs SET worker_id = {alive} WHERE id = {live_id}"
    )
    database_url = cloned_database.application_url

    listed = run(
        cloned_database,
        lambda engine: jobs.list_failed_or_stalled(engine, failed=False, stalled=True, limit=10),
    )
    live = run(
        cloned_database,
        lambda engine: jobs.retry(engine, database_url, live_id, CONTEXT, dry_run=False),
    )

    assert [job["id"] for job in listed.document["jobs"]] == [str(stalled_id)]
    assert listed.document["jobs"][0]["stalled"] is True
    assert live.exit_code == 1


def test_the_report_has_a_check_for_each_part_and_none_fails_on_a_healthy_database(
    cloned_database: ClonedDatabase,
) -> None:
    add_job(cloned_database, "failed")

    async def report() -> dict[str, tuple[str, str]]:
        engine = engine_for(cloned_database)
        try:
            settings = Settings(environment=Environment.TEST, storage_directory=None)
            checks = await build_report(engine, settings)
        finally:
            await engine.dispose()
        return {check.name: (check.status, check.detail) for check in checks}

    checks = asyncio.run(report())

    assert set(checks) == {
        "database",
        "migrations",
        "queue",
        "email_outbox",
        "orphan_objects",
        "recent_failures",
    }
    assert checks["database"][0] == "ok"
    assert checks["migrations"][0] == "ok", checks["migrations"]
    assert checks["queue"][0] == "warning"
    assert checks["orphan_objects"][0] == "skipped"
    assert checks["recent_failures"][0] == "warning"


def test_the_command_line_blocks_an_account_and_prints_json(
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    account_id = create_account(cloned_database)
    monkeypatch.setenv("APP_ENVIRONMENT", "test")
    monkeypatch.setenv("APP_DATABASE_URL", cloned_database.application_url)

    with pytest.raises(SystemExit) as stopped:
        main(
            [
                "--json",
                "accounts",
                "block",
                account_id,
                "--operator",
                "ana.martin",
                "--reason",
                "a user asked for it",
                "--yes",
            ]
        )

    assert stopped.value.code == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert status_of(cloned_database, account_id) == "blocked"


def test_blocking_also_deletes_the_links_asked_for_before(cloned_database: ClonedDatabase) -> None:
    account_id = create_account(cloned_database)
    owner_query(
        cloned_database,
        "INSERT INTO auth_tokens (id, purpose, token_hash, account_id, email, language, expires_at)"
        f" VALUES ('{new_id()}', 'email_change', decode(md5('a') || md5('b'), 'hex'),"
        f" '{account_id}', 'x@example.org', 'en', now() + interval '1 hour')",
    )

    run(
        cloned_database,
        lambda engine: accounts.block(engine, uuid.UUID(account_id), CONTEXT, dry_run=False),
    )

    assert owner_query(cloned_database, "SELECT 1 FROM auth_tokens") == []


@pytest.mark.req("CASE-ORG-048")
def test_blocking_revokes_the_open_invitations_the_account_sent_and_says_how_many(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database)
    other_id = create_account(cloned_database)
    create_session(cloned_database, account_id)
    first_team = create_team(cloned_database, account_id)
    second_team = create_team(cloned_database, account_id)
    sent = {
        create_invitation(cloned_database, first_team, account_id),
        create_invitation(cloned_database, second_team, account_id),
    }
    create_invitation(cloned_database, first_team, account_id, "accepted_at")
    create_invitation(cloned_database, first_team, other_id)
    revoked_before = create_invitation(cloned_database, first_team, account_id, "revoked_at")

    result = run(
        cloned_database,
        lambda engine: accounts.block(engine, uuid.UUID(account_id), CONTEXT, dry_run=False),
    )

    assert result.exit_code == 0
    assert revoked_invitations(cloned_database) == {*sent, revoked_before}
    assert result.document["invitations_revoked"] == 2
    assert result.document["sessions_removed"] == 1
    assert "2 invitations revoked" in result.lines[0]


@pytest.mark.req("CASE-ORG-048")
def test_a_preview_of_a_block_counts_the_invitations_and_revokes_none(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database)
    create_invitation(cloned_database, create_team(cloned_database, account_id), account_id)

    result = run(
        cloned_database,
        lambda engine: accounts.block(engine, uuid.UUID(account_id), CONTEXT, dry_run=True),
    )

    assert result.exit_code == 0
    assert result.document["invitations_revoked"] == 1
    assert "1 invitations would be revoked" in result.lines[0]
    assert revoked_invitations(cloned_database) == set()


@pytest.mark.req("CASE-ORG-048")
def test_unblocking_revokes_an_invitation_left_open_so_none_comes_back_to_life(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database, "blocked")
    left_open = create_invitation(
        cloned_database, create_team(cloned_database, account_id), account_id
    )

    result = run(
        cloned_database,
        lambda engine: accounts.unblock(engine, uuid.UUID(account_id), CONTEXT, dry_run=False),
    )

    assert result.exit_code == 0
    assert revoked_invitations(cloned_database) == {left_open}
    assert result.document["invitations_revoked"] == 1


def test_a_preview_of_a_deletion_queues_no_job_and_writes_no_event(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database)

    result = run(
        cloned_database,
        lambda engine: accounts.start_deletion(
            engine,
            uuid.UUID(account_id),
            CONTEXT,
            language="en",
            public_url_is_set=True,
            dry_run=True,
        ),
    )

    assert result.exit_code == 0
    assert status_of(cloned_database, account_id) == "active"
    assert owner_query(cloned_database, "SELECT 1 FROM procrastinate_jobs") == []
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []


def test_every_account_action_of_an_operator_carries_an_operation_identifier(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_account(cloned_database)
    run(
        cloned_database,
        lambda engine: accounts.revoke(engine, uuid.UUID(account_id), CONTEXT, dry_run=False),
    )
    run(
        cloned_database,
        lambda engine: accounts.block(engine, uuid.UUID(account_id), CONTEXT, dry_run=False),
    )
    run(
        cloned_database,
        lambda engine: accounts.unblock(engine, uuid.UUID(account_id), CONTEXT, dry_run=False),
    )

    rows = owner_query(
        cloned_database, "SELECT action, operation_id IS NOT NULL FROM audit_events ORDER BY action"
    )

    assert rows == [
        ("ops.account_blocked", True),
        ("ops.account_unblocked", True),
        ("ops.sessions_revoked", True),
    ]


def test_a_stalled_job_is_retried_and_one_asked_to_abort_is_refused(
    cloned_database: ClonedDatabase,
) -> None:
    ((dead,),) = owner_query(
        cloned_database,
        "INSERT INTO procrastinate_workers (last_heartbeat)"
        " VALUES (now() - interval '10 minutes') RETURNING id",
    )
    stalled_id = add_job(cloned_database, "doing")
    aborting_id = add_job(cloned_database, "doing")
    owner_query(
        cloned_database,
        f"UPDATE procrastinate_jobs SET worker_id = {dead} WHERE id IN ({stalled_id}, {aborting_id})",
    )
    owner_query(
        cloned_database,
        f"UPDATE procrastinate_jobs SET abort_requested = true WHERE id = {aborting_id}",
    )
    database_url = cloned_database.application_url

    retried = run(
        cloned_database,
        lambda engine: jobs.retry(engine, database_url, stalled_id, CONTEXT, dry_run=False),
    )
    aborting = run(
        cloned_database,
        lambda engine: jobs.retry(engine, database_url, aborting_id, CONTEXT, dry_run=False),
    )

    assert (retried.exit_code, aborting.exit_code) == (0, 1)
    states = {
        int(str(row[0])): str(row[1])
        for row in owner_query(cloned_database, "SELECT id, status::text FROM procrastinate_jobs")
    }
    assert states[stalled_id] == "todo"
    assert states[aborting_id] == "doing"
    assert len(events(cloned_database, "ops.job_retry_requested")) == 1


def test_the_command_line_does_nothing_without_a_terminal_or_yes(
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    account_id = create_account(cloned_database)
    monkeypatch.setenv("APP_ENVIRONMENT", "test")
    monkeypatch.setenv("APP_DATABASE_URL", cloned_database.application_url)

    with pytest.raises(SystemExit) as stopped:
        main(
            ["--json", "accounts", "block", account_id]
            + ["--operator", "ana.martin", "--reason", "a user asked for it"]
        )

    assert stopped.value.code == 1
    assert "pass --yes" in json.loads(capsys.readouterr().out)["error"]
    assert status_of(cloned_database, account_id) == "active"
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []


def test_an_unreachable_database_is_a_refusal_with_json_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "test")
    monkeypatch.setenv(
        "APP_DATABASE_URL", "postgresql+psycopg://nobody:secret-value@127.0.0.1:1/nothing"
    )

    with pytest.raises(SystemExit) as stopped:
        main(["--json", "jobs", "list"])

    output = capsys.readouterr().out
    assert stopped.value.code == 1
    assert json.loads(output)["ok"] is False
    assert "secret-value" not in output


class EventNotWrittenError(Exception):
    """Raised by a stand-in for the audit write, to prove the action goes with it."""


async def failing_record(*_arguments: object, **_keywords: object) -> None:
    raise EventNotWrittenError


@pytest.mark.req("CASE-ORG-048")
@pytest.mark.parametrize(
    ("command", "status_before"),
    [
        ("block", "active"),
        ("unblock", "blocked"),
        ("revoke", "active"),
        ("start_deletion", "active"),
    ],
)
def test_an_operations_event_that_cannot_be_written_rolls_the_action_back(
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    status_before: str,
) -> None:
    account_id = create_account(cloned_database, status_before)
    create_session(cloned_database, account_id)
    create_invitation(cloned_database, create_team(cloned_database, account_id), account_id)
    monkeypatch.setattr("app.platform.accounts.operations.record_event", failing_record)
    target = uuid.UUID(account_id)

    def call(engine: AsyncEngine) -> Awaitable[CommandResult]:
        if command == "start_deletion":
            return accounts.start_deletion(
                engine, target, CONTEXT, language="en", public_url_is_set=True, dry_run=False
            )
        action: Callable[..., Awaitable[CommandResult]] = getattr(accounts, command)
        return action(engine, target, CONTEXT, dry_run=False)

    with pytest.raises(EventNotWrittenError):
        run(cloned_database, call)

    assert status_of(cloned_database, account_id) == status_before
    assert revoked_invitations(cloned_database) == set()
    assert len(owner_query(cloned_database, "SELECT 1 FROM sessions")) == 1
    assert owner_query(cloned_database, "SELECT 1 FROM procrastinate_jobs") == []
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []


def test_a_preview_of_a_retry_or_a_cancel_touches_neither_the_job_nor_the_log(
    cloned_database: ClonedDatabase,
) -> None:
    failed_id = add_job(cloned_database, "failed")
    waiting_id = add_job(cloned_database, "todo")
    database_url = cloned_database.application_url

    retried = run(
        cloned_database,
        lambda engine: jobs.retry(engine, database_url, failed_id, CONTEXT, dry_run=True),
    )
    canceled = run(
        cloned_database,
        lambda engine: jobs.cancel(engine, database_url, waiting_id, CONTEXT, dry_run=True),
    )

    assert (retried.exit_code, canceled.exit_code) == (0, 0)
    assert owner_query(cloned_database, "SELECT 1 FROM audit_events") == []
    states = {
        str(row[0]): str(row[1])
        for row in owner_query(
            cloned_database, "SELECT id::text, status::text FROM procrastinate_jobs"
        )
    }
    assert states == {str(failed_id): "failed", str(waiting_id): "todo"}
