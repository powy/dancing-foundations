# ruff: noqa: S608 - the SQL of these tests is built from constants of this file
"""The operator tables and the command that creates an operator, on a real database (ADR-0116).

Each test works on its own copy of the migrated database, as the application role; what is read
back is read as the owner role.
"""

import asyncio
import datetime as dt
import json
import re
from collections.abc import Awaitable, Callable

import pytest
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from foundation_auth.second_factor import hash_recovery_code
from foundation_auth.tokens import hash_token
from sqlalchemy import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from test_auth_tables import rights_of

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.database import create_session_factory
from app.core.operator import OperatorContext
from app.operations import operators
from app.operations.cli import main
from app.operations.result import CommandResult, render
from app.platform.operators.api import OperatorRole
from app.platform.tasks import purges

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

CONTEXT = OperatorContext("ana.martin", Environment.TEST, "the first operator of the product")
SETTINGS = Settings(
    environment=Environment.TEST,
    backoffice_url="https://backoffice.example.org",
    application_name="Dancing",
    enabled_locales=("en", "fr"),
)
ADDRESS = "lea@example.org"
OPERATOR_ID = "018f0000-0000-7000-8000-000000000001"
HASH = "decode(md5(gen_random_uuid()::text) || md5(gen_random_uuid()::text), 'hex')"
ENCRYPTED = "decode(repeat('ab', 48), 'hex')"
KEY_ID = "0123456789abcdef"

# What the application role may do with each table, as the revisions grant it (ADR-0081).
DECLARED_RIGHTS: dict[str, set[str]] = {
    "operators": {"SELECT", "INSERT", "UPDATE"},
    "operator_credentials": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "operator_factors": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "operator_sessions": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "operator_pending_sign_ins": {"SELECT", "INSERT", "DELETE"},
    "operator_invitations": {"SELECT", "INSERT", "UPDATE", "DELETE"},
}


def run[Result](
    database: ClonedDatabase, command: Callable[[AsyncEngine], Awaitable[Result]]
) -> Result:
    async def go() -> Result:
        engine = engine_for(database)
        try:
            return await command(engine)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def create(  # noqa: PLR0913 - the inputs a test changes, each with its usual value
    engine: AsyncEngine,
    *,
    address: str = ADDRESS,
    display_name: str = " Léa Moreau ",
    language: str | None = None,
    settings: Settings = SETTINGS,
    dry_run: bool = False,
) -> Awaitable[CommandResult]:
    return operators.create(
        engine,
        settings,
        CONTEXT,
        address=address,
        display_name=display_name,
        role=OperatorRole.LEAD,
        language=language,
        dry_run=dry_run,
    )


def count(database: ClonedDatabase, table: str) -> int:
    return int(str(owner_query(database, f"SELECT count(*) FROM {table}")[0][0]))


def nothing_was_written(database: ClonedDatabase) -> bool:
    tables = (*DECLARED_RIGHTS, "email_outbox", "procrastinate_jobs", "audit_events")
    return all(count(database, table) == 0 for table in tables)


def add_operator(database: ClonedDatabase) -> None:
    owner_query(
        database,
        "INSERT INTO operators (id, email, display_name, role, status, language)"
        f" VALUES ('{OPERATOR_ID}', '{ADDRESS}', 'Léa', 'lead', 'active', 'en')",
    )


def test_the_application_role_has_exactly_the_declared_rights_on_the_operator_tables(
    cloned_database: ClonedDatabase,
) -> None:
    found = {table: rights_of(cloned_database, table) for table in DECLARED_RIGHTS}

    assert found == DECLARED_RIGHTS


def test_the_application_role_changes_only_the_columns_an_enrollment_a_sign_in_and_a_proof_write(
    cloned_database: ClonedDatabase,
) -> None:
    role = make_url(cloned_database.application_url).username
    updatable = owner_query(
        cloned_database,
        "SELECT table_name, column_name FROM information_schema.column_privileges"
        f" WHERE grantee = '{role}' AND privilege_type = 'UPDATE'"
        " AND table_name LIKE 'operator%' ORDER BY 1, 2",
    )

    # An operator's email and role are not among them.
    assert updatable == [
        ("operator_credentials", "password_hash"),
        ("operator_credentials", "updated_at"),
        ("operator_factors", "last_accepted_step"),
        ("operator_factors", "recovery_code_hashes"),
        ("operator_invitations", "accepted_at"),
        ("operator_invitations", "token_hash"),
        ("operator_sessions", "last_seen_at"),
        ("operator_sessions", "second_factor_proved_at"),
        ("operator_sessions", "token_hash"),
        ("operators", "last_sign_in_at"),
        ("operators", "status"),
        ("operators", "updated_at"),
        ("operators", "version"),
    ]


@pytest.mark.req("CASE-OPS-004")
@pytest.mark.req("BKO-R4")
def test_the_command_creates_an_invited_operator_with_an_open_invitation(
    cloned_database: ClonedDatabase,
) -> None:
    before = utc_now()

    result = run(cloned_database, lambda engine: create(engine, address=" Lea@Example.org "))

    assert result.exit_code == 0
    assert owner_query(
        cloned_database,
        "SELECT email, display_name, role, status, language, invited_by, version FROM operators",
    ) == [(ADDRESS, "Léa Moreau", "lead", "invited", "en", None, 1)]
    ((expires_at, accepted_at, revoked_at),) = owner_query(
        cloned_database, "SELECT expires_at, accepted_at, revoked_at FROM operator_invitations"
    )
    assert isinstance(expires_at, dt.datetime)
    lifetime = expires_at - before
    assert dt.timedelta(hours=24) <= lifetime < dt.timedelta(hours=24, minutes=1)
    assert (accepted_at, revoked_at) == (None, None)
    assert result.document["expires_at"] == expires_at
    # No password and no factor before the invitation is accepted.
    assert count(cloned_database, "operator_credentials") == 0
    assert count(cloned_database, "operator_factors") == 0


@pytest.mark.req("CASE-OPS-005")
@pytest.mark.req("BKO-R7")
def test_the_link_is_emailed_the_code_is_shown_and_only_their_hashes_are_stored(
    cloned_database: ClonedDatabase,
) -> None:
    result = run(cloned_database, create)

    code = str(result.document["enrollment_code"])
    ((recipient, text_body, html_body),) = owner_query(
        cloned_database, "SELECT recipient, text_body, html_body FROM email_outbox"
    )
    link = re.search(
        r"https://backoffice\.example\.org/invite#token=([A-Za-z0-9_-]{43})\n", str(text_body)
    )
    assert recipient == ADDRESS
    assert link is not None
    token = link.group(1)
    assert owner_query(
        cloned_database,
        "SELECT encode(token_hash, 'hex'), encode(enrollment_code_hash, 'hex')"
        " FROM operator_invitations",
    ) == [((hash_token(token) or b"").hex(), (hash_recovery_code(code) or b"").hex())]
    # Each secret goes one way only: the code is in no email, the link in no answer.
    assert code not in f"{text_body}{html_body}"
    for as_json in (True, False):
        answer = render(result, as_json=as_json)
        assert code in answer
        assert token not in answer
        assert ADDRESS not in answer


def test_the_email_and_its_audit_event_are_written_with_the_operator(
    cloned_database: ClonedDatabase,
) -> None:
    result = run(cloned_database, create)

    ((task,),) = owner_query(cloned_database, "SELECT task_name FROM procrastinate_jobs")
    ((actor_type, actor_id, target_type, target_id, operation_id, details),) = owner_query(
        cloned_database,
        "SELECT actor_type, actor_id, target_type, target_id, operation_id, details::text"
        " FROM audit_events WHERE action = 'ops.operator_invited'",
    )
    ((operator_id,),) = owner_query(cloned_database, "SELECT id FROM operators")
    assert task == "platform.email.send"
    assert (actor_type, actor_id) == ("operator", None)
    assert (target_type, target_id) == ("operator", operator_id)
    assert result.document["operator_id"] == operator_id
    assert result.document["operation_id"] == operation_id
    assert json.loads(str(details)) == {
        "operator": "ana.martin",
        "identity": "declared",
        "environment": "test",
        "reason": "the first operator of the product",
        "role": "lead",
    }


@pytest.mark.req("CASE-OPS-004")
def test_the_same_address_is_refused_the_second_time_and_the_first_invitation_stands(
    cloned_database: ClonedDatabase,
) -> None:
    run(cloned_database, create)
    before = owner_query(cloned_database, "SELECT * FROM operator_invitations")

    again = run(cloned_database, lambda engine: create(engine, address="LEA@example.org"))

    assert again.exit_code == 1
    assert "enrollment_code" not in again.document
    assert count(cloned_database, "operators") == 1
    assert owner_query(cloned_database, "SELECT * FROM operator_invitations") == before
    assert count(cloned_database, "email_outbox") == 1
    assert count(cloned_database, "audit_events") == 1


@pytest.mark.req("CASE-OPS-004")
def test_two_commands_at_once_for_one_address_create_one_operator(
    cloned_database: ClonedDatabase,
) -> None:
    async def both(engine: AsyncEngine) -> list[CommandResult]:
        return list(await asyncio.gather(create(engine), create(engine)))

    results = run(cloned_database, both)

    assert sorted(result.exit_code for result in results) == [0, 1]
    assert count(cloned_database, "operators") == 1
    assert count(cloned_database, "operator_invitations") == 1
    assert count(cloned_database, "email_outbox") == 1
    assert count(cloned_database, "audit_events") == 1


def test_a_preview_writes_nothing_and_shows_no_code(cloned_database: ClonedDatabase) -> None:
    result = run(cloned_database, lambda engine: create(engine, dry_run=True))

    assert result.exit_code == 0
    assert result.document == {"ok": True, "dry_run": True, "role": "lead"}
    assert "code" not in render(result, as_json=False)
    assert nothing_was_written(cloned_database)


def test_a_preview_refuses_an_address_already_used(cloned_database: ClonedDatabase) -> None:
    run(cloned_database, create)

    preview = run(cloned_database, lambda engine: create(engine, dry_run=True))

    assert preview.exit_code == 1
    assert count(cloned_database, "operators") == 1
    assert count(cloned_database, "email_outbox") == 1
    assert count(cloned_database, "audit_events") == 1


def test_the_operator_and_the_email_take_the_language_asked_for(
    cloned_database: ClonedDatabase,
) -> None:
    run(cloned_database, lambda engine: create(engine, language="fr"))

    assert owner_query(cloned_database, "SELECT language FROM operators") == [("fr",)]
    assert owner_query(cloned_database, "SELECT subject FROM email_outbox") == [
        ("Vous êtes invité au backoffice de Dancing",)
    ]


def test_what_cannot_be_invited_is_refused_before_anything_is_written(
    cloned_database: ClonedDatabase,
) -> None:
    no_address = SETTINGS.model_copy(update={"backoffice_url": None})

    refusals = [
        run(cloned_database, lambda engine: create(engine, settings=no_address)),
        run(cloned_database, lambda engine: create(engine, address="not an address")),
        run(cloned_database, lambda engine: create(engine, display_name="Léa\nMoreau")),
        run(cloned_database, lambda engine: create(engine, language="de")),
    ]

    assert [refusal.exit_code for refusal in refusals] == [1, 1, 1, 1]
    assert "APP_BACKOFFICE_URL" in refusals[0].lines[0]
    assert nothing_was_written(cloned_database)


def test_an_event_that_cannot_be_written_leaves_no_operator_and_no_email(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    class EventNotWrittenError(Exception):
        pass

    async def failing_record(*_arguments: object, **_options: object) -> None:
        raise EventNotWrittenError

    monkeypatch.setattr("app.platform.operators.invitations.record_event", failing_record)

    with pytest.raises(EventNotWrittenError):
        run(cloned_database, create)

    assert nothing_was_written(cloned_database)


@pytest.mark.req("CTR-R21")
def test_the_command_line_creates_the_operator_and_prints_the_contracts_object(
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "test")
    monkeypatch.setenv("APP_DATABASE_URL", cloned_database.application_url)
    monkeypatch.setenv("APP_BACKOFFICE_URL", "https://backoffice.example.org")

    with pytest.raises(SystemExit) as stopped:
        main(
            ["--json", "operators", "create", "--email", ADDRESS, "--name", "Léa", "--role"]
            + ["lead", "--operator", "ana.martin", "--reason", "the first operator", "--yes"]
        )

    printed = capsys.readouterr()
    document = json.loads(printed.out)
    assert stopped.value.code == 0
    assert set(document) == {
        "ok",
        "dry_run",
        "operator_id",
        "operation_id",
        "role",
        "expires_at",
        "enrollment_code",
    }
    # The plan goes to the standard error, which a host keeps: no code, no whole address.
    assert "l***@example.org" in printed.err
    assert ADDRESS not in printed.err
    assert document["enrollment_code"] not in printed.err


@pytest.mark.parametrize(
    "email",
    ["Lea@example.org", " lea@example.org", "no-at-sign", "@example.org", "x" * 250 + "@e.org"],
)
def test_the_database_refuses_an_address_that_is_not_in_its_stored_form(
    cloned_database: ClonedDatabase, email: str
) -> None:
    with pytest.raises(IntegrityError, match="ck_operators_email_is_normalized"):
        owner_query(
            cloned_database,
            "INSERT INTO operators (id, email, display_name, role, status, language)"
            f" VALUES ('{OPERATOR_ID}', '{email}', 'Léa', 'lead', 'invited', 'en')",
        )


@pytest.mark.parametrize(
    "values",
    [
        pytest.param(f"'totp', {ENCRYPTED}, '{KEY_ID}', 7, ARRAY[{HASH}]", id="totp with codes"),
        pytest.param("'totp', NULL, NULL, NULL, NULL", id="totp without a secret"),
        pytest.param(f"'totp', {HASH}, '{KEY_ID}', NULL, NULL", id="a secret of 32 bytes"),
        pytest.param(f"'totp', {ENCRYPTED}, 'KEY', NULL, NULL", id="a malformed key identifier"),
        pytest.param("'recovery_codes', NULL, NULL, NULL, NULL", id="recovery without codes"),
        pytest.param(
            f"'recovery_codes', NULL, NULL, NULL, array_fill({HASH}, ARRAY[11])", id="eleven codes"
        ),
        pytest.param("'sms', NULL, NULL, NULL, NULL", id="an unknown type"),
    ],
)
def test_the_database_refuses_a_factor_that_does_not_hold_its_types_data(
    cloned_database: ClonedDatabase, values: str
) -> None:
    add_operator(cloned_database)

    with pytest.raises(IntegrityError, match="ck_operator_factors"):
        owner_query(cloned_database, insert_factor(values))


def insert_factor(values: str) -> str:
    return (
        "INSERT INTO operator_factors (id, operator_id, type, encrypted_secret, key_id,"
        " last_accepted_step, recovery_code_hashes)"
        f" VALUES (gen_random_uuid(), '{OPERATOR_ID}', {values})"
    )


def test_an_operator_has_authenticators_and_one_set_of_recovery_codes(
    cloned_database: ClonedDatabase,
) -> None:
    add_operator(cloned_database)
    authenticator = insert_factor(f"'totp', {ENCRYPTED}, '{KEY_ID}', NULL, NULL")
    recovery_codes = insert_factor(f"'recovery_codes', NULL, NULL, NULL, ARRAY[{HASH}, {HASH}]")
    for statement in (authenticator, authenticator, recovery_codes):
        owner_query(cloned_database, statement)

    with pytest.raises(IntegrityError, match="uq_operator_factors_one_recovery_set"):
        owner_query(cloned_database, recovery_codes)


def insert_invitation(*, expires: str, ended: str = "", ended_at: str = "") -> str:
    column = f", {ended}" if ended else ""
    value = f", now() - interval '{ended_at}'" if ended else ""
    return (
        "INSERT INTO operator_invitations"
        f" (id, operator_id, token_hash, enrollment_code_hash, expires_at{column})"
        f" VALUES (gen_random_uuid(), '{OPERATOR_ID}', {HASH}, {HASH},"
        f" now() - interval '{expires}'{value})"
    )


def test_an_operator_has_one_open_invitation_at_a_time(cloned_database: ClonedDatabase) -> None:
    add_operator(cloned_database)
    owner_query(
        cloned_database,
        insert_invitation(expires="-1 day", ended="revoked_at", ended_at="1 minute"),
    )
    owner_query(cloned_database, insert_invitation(expires="-1 day"))

    with pytest.raises(IntegrityError, match="uq_operator_invitations_one_open_per_operator"):
        owner_query(cloned_database, insert_invitation(expires="-1 day"))


def purged(database: ClonedDatabase, name: str) -> int:
    async def purge(engine: AsyncEngine) -> int:
        return int(await getattr(purges, name)(create_session_factory(engine)))

    return run(database, purge)


def test_the_invitation_purge_removes_what_ended_more_than_seven_days_ago_and_nothing_open(
    cloned_database: ClonedDatabase,
) -> None:
    add_operator(cloned_database)
    for ended, ended_at in (
        ("accepted_at", "8 days"),
        ("revoked_at", "8 days"),
        ("accepted_at", "6 days"),
        ("revoked_at", "6 days"),
    ):
        owner_query(
            cloned_database,
            insert_invitation(expires="-1 hour", ended=ended, ended_at=ended_at),
        )
    owner_query(cloned_database, insert_invitation(expires="-1 hour"))

    assert purged(cloned_database, "purge_operator_invitations_in_batches") == 2
    assert count(cloned_database, "operator_invitations") == 3

    # One that expired is kept as long as one that was accepted or revoked.
    owner_query(
        cloned_database, "UPDATE operator_invitations SET expires_at = now() - interval '6 days'"
    )
    assert purged(cloned_database, "purge_operator_invitations_in_batches") == 0
    owner_query(
        cloned_database, "UPDATE operator_invitations SET expires_at = now() - interval '8 days'"
    )
    assert purged(cloned_database, "purge_operator_invitations_in_batches") == 3
    # The operator stays: only the invitation goes.
    assert count(cloned_database, "operators") == 1


def test_the_session_purge_removes_the_sessions_expired_for_a_day_and_never_a_usable_one(
    cloned_database: ClonedDatabase,
) -> None:
    add_operator(cloned_database)
    for expired in ("25 hours", "23 hours", "-1 hour"):
        owner_query(
            cloned_database,
            "INSERT INTO operator_sessions"
            " (id, operator_id, token_hash, second_factor, created_at, expires_at)"
            f" VALUES (gen_random_uuid(), '{OPERATOR_ID}', {HASH}, 'totp',"
            f" now() - interval '3 days', now() - interval '{expired}')",
        )

    assert purged(cloned_database, "purge_operator_sessions_in_batches") == 1
    assert count(cloned_database, "operator_sessions") == 2


def test_the_pending_sign_in_purge_removes_those_expired_for_a_day_and_never_a_usable_one(
    cloned_database: ClonedDatabase,
) -> None:
    add_operator(cloned_database)
    for expired in ("25 hours", "23 hours", "-4 minutes"):
        owner_query(
            cloned_database,
            "INSERT INTO operator_pending_sign_ins"
            " (id, operator_id, token_hash, created_at, expires_at)"
            f" VALUES (gen_random_uuid(), '{OPERATOR_ID}', {HASH},"
            f" now() - interval '3 days', now() - interval '{expired}')",
        )

    assert purged(cloned_database, "purge_operator_pending_sign_ins_in_batches") == 1
    assert count(cloned_database, "operator_pending_sign_ins") == 2
