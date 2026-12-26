# ruff: noqa: S608 - the SQL of these tests is built from constants of this file
"""The command that resets an operator's access, on a real database (ADR-0116, rule 9; BKO-D50).

What a person sees over HTTP is checked by the conformance suite (`CONF-OPS-024`); here, what only
the database, the command's answer or two transactions at once show.
"""

import asyncio
import json
import re
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.second_factor import hash_enrollment_code
from foundation_auth.tokens import hash_token
from sqlalchemy import Insert, insert
from sqlalchemy.ext.asyncio import AsyncEngine
from test_operator_enrollment import ACCEPT, CONFIRM, ENROLL, Invitation, code_of, enroll
from test_operator_enrollment import COOKIE as ENROLLMENT_COOKIE
from test_operator_fresh_proof import someone_waits_for_a_lock
from test_operator_sign_in import (
    ADDRESS,
    FACTOR,
    OPERATOR_ID,
    PENDING_COOKIE,
    SESSION_COOKIE,
    Enrolled,
    add_enrolled_operator,
    count,
    give_password,
    post,
    read_session,
    recovery,
    refusal,
    settings_for,
    sign_in,
    suspend,
    totp,
    wait_for_time_in_window,
)
from test_operators import HASH, SETTINGS, create, run

from app.backoffice import create_backoffice_app
from app.core.config import Environment, Settings
from app.core.operator import OperatorContext
from app.operations import operators
from app.operations.cli import main
from app.operations.result import CommandResult, render
from app.platform.audit.api import record_event
from app.platform.operators.models import OperatorCredential

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

CONTEXT = OperatorContext("ana.martin", Environment.TEST, "the phone was lost")
OTHER_ID = "018f0000-0000-7000-8000-000000000009"
OPERATOR_TABLES = (
    "operators",
    "operator_credentials",
    "operator_factors",
    "operator_sessions",
    "operator_pending_sign_ins",
    "operator_invitations",
)
SESSION_REQUIRED = (401, "operator_session_required")
INVALID_INVITATION = (400, "invalid_invitation")


@pytest.fixture
def operator(cloned_database: ClonedDatabase) -> Enrolled:
    return add_enrolled_operator(cloned_database)


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    wait_for_time_in_window(cloned_database)
    application = create_backoffice_app(settings_for(cloned_database))
    with TestClient(application, headers=CSRF_PROOF) as client:
        yield client


def reset(
    database: ClonedDatabase,
    *,
    address: str = ADDRESS,
    settings: Settings = SETTINGS,
    dry_run: bool = False,
) -> CommandResult:
    async def command(engine: AsyncEngine) -> CommandResult:
        return await operators.reset(engine, settings, CONTEXT, address=address, dry_run=dry_run)

    return run(database, command)


def links_sent(database: ClonedDatabase) -> list[str]:
    """The tokens of the links emailed to the operator, the oldest first."""
    rows = owner_query(
        database,
        f"SELECT text_body FROM email_outbox WHERE recipient = '{ADDRESS}' ORDER BY created_at, id",
    )
    links = [re.search(r"/invite#token=([A-Za-z0-9_-]{43})\n", str(body)) for (body,) in rows]
    return [link.group(1) for link in links if link is not None]


def invitation_of(database: ClonedDatabase, result: CommandResult) -> Invitation:
    """The two secrets of the invitation a command has just started."""
    return Invitation(links_sent(database)[-1], str(result.document["enrollment_code"]))


def stored(database: ClonedDatabase, tables: tuple[str, ...] = OPERATOR_TABLES) -> dict[str, Any]:
    return {
        table: owner_query(database, f"SELECT * FROM {table} ORDER BY {table}::text")
        for table in (*tables, "email_outbox", "audit_events", "procrastinate_jobs")
    }


def add_someone_else(database: ClonedDatabase) -> None:
    """Another operator, with a row in each table."""
    for statement in (
        "INSERT INTO operators (id, email, display_name, role, status, language)"
        f" VALUES ('{OTHER_ID}', 'noe@example.org', 'Noé', 'support', 'active', 'en')",
        "INSERT INTO operator_credentials (operator_id, password_hash)"
        f" VALUES ('{OTHER_ID}', '$argon2id$other')",
        "INSERT INTO operator_factors (id, operator_id, type, recovery_code_hashes)"
        f" VALUES (gen_random_uuid(), '{OTHER_ID}', 'recovery_codes', ARRAY[{HASH}])",
        "INSERT INTO operator_sessions (id, operator_id, token_hash, second_factor, expires_at)"
        f" VALUES (gen_random_uuid(), '{OTHER_ID}', {HASH}, 'totp', now() + interval '1 hour')",
        "INSERT INTO operator_pending_sign_ins (id, operator_id, token_hash, expires_at)"
        f" VALUES (gen_random_uuid(), '{OTHER_ID}', {HASH}, now() + interval '5 minutes')",
        "INSERT INTO operator_invitations"
        " (id, operator_id, token_hash, enrollment_code_hash, expires_at)"
        f" VALUES (gen_random_uuid(), '{OTHER_ID}', {HASH}, {HASH}, now() + interval '1 day')",
    ):
        owner_query(database, statement)


def rows_of_someone_else(database: ClonedDatabase) -> list[object]:
    return [
        owner_query(
            database,
            f"SELECT * FROM {table}"
            f" WHERE {'id' if table == 'operators' else 'operator_id'} = '{OTHER_ID}'",
        )
        for table in OPERATOR_TABLES
    ]


@pytest.mark.req("CASE-OPS-029")
@pytest.mark.req("BKO-R5")
@pytest.mark.req("BKO-R7")
def test_a_reset_deletes_every_way_in_and_leaves_one_open_invitation(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api)
    give_password(api)
    add_someone_else(cloned_database)
    someone_else = rows_of_someone_else(cloned_database)

    result = reset(cloned_database, address=" Lea@Example.org ")

    assert result.exit_code == 0
    for table in (
        "operator_credentials",
        "operator_factors",
        "operator_sessions",
        "operator_pending_sign_ins",
    ):
        of_the_operator = f"SELECT 1 FROM {table} WHERE operator_id = '{OPERATOR_ID}'"
        assert owner_query(cloned_database, of_the_operator) == [], table
    assert owner_query(
        cloned_database,
        "SELECT email, display_name, role, status, language, version, last_sign_in_at IS NOT NULL"
        f" FROM operators WHERE id = '{OPERATOR_ID}'",
    ) == [(ADDRESS, "Léa", "lead", "invited", "en", 2, True)]
    assert owner_query(
        cloned_database,
        "SELECT expires_at, expires_at - created_at = interval '24 hours', accepted_at, revoked_at"
        f" FROM operator_invitations WHERE operator_id = '{OPERATOR_ID}'",
    ) == [(result.document["expires_at"], True, None, None)]
    assert rows_of_someone_else(cloned_database) == someone_else


@pytest.mark.req("CASE-OPS-029")
@pytest.mark.req("BKO-R7")
def test_the_new_link_is_emailed_the_new_code_is_shown_and_only_their_hashes_are_stored(
    cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    result = reset(cloned_database)

    invitation = invitation_of(cloned_database, result)
    assert owner_query(
        cloned_database,
        "SELECT encode(token_hash, 'hex'), encode(enrollment_code_hash, 'hex')"
        " FROM operator_invitations",
    ) == [
        (
            (hash_token(invitation.token) or b"").hex(),
            (hash_enrollment_code(invitation.enrollment_code) or b"").hex(),
        )
    ]
    ((text_body, html_body),) = owner_query(
        cloned_database, "SELECT text_body, html_body FROM email_outbox"
    )
    assert invitation.enrollment_code not in f"{text_body}{html_body}"
    for as_json in (True, False):
        answer = render(result, as_json=as_json)
        assert invitation.enrollment_code in answer
        assert invitation.token not in answer
        assert ADDRESS not in answer


def test_the_email_is_the_invitation_in_the_operators_language(
    cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    owner_query(cloned_database, "UPDATE operators SET language = 'fr'")

    reset(cloned_database)

    assert owner_query(cloned_database, "SELECT recipient, subject FROM email_outbox") == [
        (ADDRESS, "Vous êtes invité au backoffice de Dancing")
    ]


@pytest.mark.req("CASE-OPS-029")
@pytest.mark.req("BKO-R7")
def test_a_sign_in_waiting_for_its_second_factor_ends_with_the_reset(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    give_password(api)

    reset(cloned_database)

    assert refusal(post(api, FACTOR, totp())) == SESSION_REQUIRED
    assert refusal(post(api, FACTOR, recovery(operator.recovery_codes[0]))) == SESSION_REQUIRED
    assert count(cloned_database, "operator_sessions") == 0


@pytest.mark.req("CASE-OPS-030")
@pytest.mark.req("BKO-R7")
@pytest.mark.parametrize("finished", [True, False], ids=["finished", "under way"])
def test_an_enrollment_from_before_the_reset_opens_nothing(
    api: TestClient, cloned_database: ClonedDatabase, *, finished: bool
) -> None:
    created = run(cloned_database, create)
    post(api, ACCEPT, invitation_of(cloned_database, created).body())
    cookie = {"Cookie": f"{ENROLLMENT_COOKIE}={api.cookies[ENROLLMENT_COOKIE]}"}
    code = code_of(enroll(api))
    if finished:
        assert post(api, CONFIRM, code).status_code == 200
    api.cookies.clear()

    result = reset(cloned_database)

    # The operator is `invited` again, and the enrollment is less than 30 minutes old.
    assert refusal(api.post(ENROLL, headers=cookie)) == SESSION_REQUIRED
    assert refusal(api.post(CONFIRM, json=code, headers=cookie)) == SESSION_REQUIRED
    assert count(cloned_database, "operator_factors") == 0
    # The password of that enrollment does not stand in the way of the new one.
    accepted = post(api, ACCEPT, invitation_of(cloned_database, result).body())
    assert accepted.status_code == 204


@pytest.mark.req("CASE-OPS-030")
@pytest.mark.req("BKO-R7")
@pytest.mark.parametrize("age", ["0 hours", "25 hours"], ids=["still open", "expired"])
def test_an_operator_who_never_accepted_is_invited_again_and_the_first_secrets_are_refused(
    api: TestClient, cloned_database: ClonedDatabase, age: str
) -> None:
    created = run(cloned_database, create)
    first = invitation_of(cloned_database, created)
    owner_query(
        cloned_database,
        f"UPDATE operator_invitations SET created_at = created_at - interval '{age}',"
        f" expires_at = expires_at - interval '{age}'",
    )

    result = reset(cloned_database)

    second = invitation_of(cloned_database, result)
    assert result.document["operator_id"] == created.document["operator_id"]
    assert count(cloned_database, "operator_invitations") == 1
    for mixed in (
        first,
        Invitation(first.token, second.enrollment_code),
        Invitation(second.token, first.enrollment_code),
    ):
        assert refusal(post(api, ACCEPT, mixed.body())) == INVALID_INVITATION
    assert post(api, ACCEPT, second.body()).status_code == 204


@pytest.mark.req("CASE-OPS-031")
def test_the_reset_writes_its_audit_event_without_any_personal_data(
    cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    result = reset(cloned_database)

    ((actor, actor_id, organization, target_type, target_id, operation_id, details),) = owner_query(
        cloned_database,
        "SELECT actor_type, actor_id, organization_id, target_type, target_id, operation_id,"
        " details::text FROM audit_events WHERE action = 'ops.operator_access_reset'",
    )
    assert count(cloned_database, "audit_events") == 1
    assert (actor, actor_id, organization) == ("operator", None, None)
    assert (target_type, target_id) == ("operator", OPERATOR_ID)
    assert result.document["operator_id"] == OPERATOR_ID
    assert result.document["operation_id"] == operation_id
    assert json.loads(str(details)) == {
        "operator": "ana.martin",
        "identity": "declared",
        "environment": "test",
        "reason": "the phone was lost",
    }


@pytest.mark.req("CASE-OPS-031")
def test_an_event_that_cannot_be_written_leaves_the_access_as_it_was(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class EventNotWrittenError(Exception):
        pass

    async def failing_record(*_arguments: object, **_options: object) -> None:
        raise EventNotWrittenError

    sign_in(api)
    before = stored(cloned_database)
    monkeypatch.setattr("app.platform.operators.access_reset.record_event", failing_record)

    with pytest.raises(EventNotWrittenError):
        reset(cloned_database)

    assert stored(cloned_database) == before
    assert read_session(api).status_code == 200


@pytest.mark.req("CASE-OPS-031")
def test_a_preview_writes_nothing_and_shows_no_code(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api)
    before = stored(cloned_database)

    result = reset(cloned_database, dry_run=True)

    assert result.exit_code == 0
    assert result.document == {"ok": True, "dry_run": True, "operator_id": OPERATOR_ID}
    assert "code" not in render(result, as_json=False)
    assert stored(cloned_database) == before


@pytest.mark.req("CASE-OPS-031")
@pytest.mark.parametrize("dry_run", [False, True], ids=["for real", "preview"])
def test_what_cannot_be_reset_is_refused_and_nothing_is_written(
    cloned_database: ClonedDatabase, operator: Enrolled, *, dry_run: bool
) -> None:
    before = stored(cloned_database)
    no_link = SETTINGS.model_copy(update={"backoffice_url": None})

    unknown = reset(cloned_database, address="noe@example.org", dry_run=dry_run)
    malformed = reset(cloned_database, address="not an address", dry_run=dry_run)
    without_link = reset(cloned_database, settings=no_link, dry_run=dry_run)

    assert [result.exit_code for result in (unknown, malformed, without_link)] == [1, 1, 1]
    assert unknown.document == malformed.document
    assert set(unknown.document) == {"ok", "error"}
    assert "APP_BACKOFFICE_URL" in without_link.lines[0]
    assert stored(cloned_database) == before


@pytest.mark.req("CASE-OPS-031")
@pytest.mark.req("BKO-R2")
@pytest.mark.parametrize("dry_run", [False, True], ids=["for real", "preview"])
def test_a_suspended_operator_is_refused_since_a_reset_would_let_them_back_in(
    cloned_database: ClonedDatabase, operator: Enrolled, *, dry_run: bool
) -> None:
    suspend(cloned_database)
    before = stored(cloned_database)

    result = reset(cloned_database, dry_run=dry_run)

    assert result.exit_code == 1
    assert "suspended" in result.lines[0]
    assert stored(cloned_database) == before


def wait_for_a_blocked_transaction(database: ClonedDatabase) -> None:
    deadline = time.monotonic() + 10
    while not someone_waits_for_a_lock(database):
        assert time.monotonic() < deadline, "nobody waited for a lock"
        time.sleep(0.02)


@pytest.mark.req("CASE-OPS-032")
def test_two_resets_at_once_leave_the_invitation_of_the_last(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    async def both(engine: AsyncEngine) -> list[CommandResult]:
        one = operators.reset(engine, SETTINGS, CONTEXT, address=ADDRESS, dry_run=False)
        other = operators.reset(engine, SETTINGS, CONTEXT, address=ADDRESS, dry_run=False)
        return list(await asyncio.gather(one, other))

    results = run(cloned_database, both)

    assert [result.exit_code for result in results] == [0, 0]
    assert count(cloned_database, "operator_invitations") == 1
    codes = [str(result.document["enrollment_code"]) for result in results]
    answers = [
        post(api, ACCEPT, Invitation(token, code).body()).status_code
        for token in links_sent(cloned_database)
        for code in codes
    ]
    assert sorted(answers) == [204, 400, 400, 400]


@pytest.mark.req("CASE-OPS-032")
def test_an_acceptance_under_way_when_the_reset_starts_leaves_no_password(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = run(cloned_database, create)
    invitation = invitation_of(cloned_database, created)
    resets: list[Future[CommandResult]] = []

    def reset_before_the_password(table: type[OperatorCredential]) -> Insert:
        # The invitation is used up, and the password not written yet.
        resets.append(thread.submit(reset, cloned_database))
        wait_for_a_blocked_transaction(cloned_database)
        return insert(table)

    monkeypatch.setattr("app.platform.operators.enrollment.insert", reset_before_the_password)
    with ThreadPoolExecutor(1) as thread:
        accepted = post(api, ACCEPT, invitation.body())

    assert accepted.status_code == 204
    assert resets[0].result().exit_code == 0
    assert count(cloned_database, "operator_credentials") == 0
    assert count(cloned_database, "operator_invitations") == 1
    assert refusal(post(api, ENROLL)) == SESSION_REQUIRED


@pytest.mark.req("CASE-OPS-032")
@pytest.mark.req("BKO-R5")
def test_a_sign_in_under_way_when_the_reset_starts_leaves_no_session(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    give_password(api)
    resets: list[Future[CommandResult]] = []

    async def reset_before_the_event(*arguments: Any, **options: Any) -> None:
        # The sign-in holds the operator's row, and its session is not committed yet.
        resets.append(thread.submit(reset, cloned_database))
        wait_for_a_blocked_transaction(cloned_database)
        await record_event(*arguments, **options)

    monkeypatch.setattr("app.platform.operators.sign_in.record_event", reset_before_the_event)
    with ThreadPoolExecutor(1) as thread:
        signed_in = post(api, FACTOR, totp())

    assert signed_in.status_code == 200
    assert resets[0].result().exit_code == 0
    # Rows, not the answer to the session: an invited operator is refused in any case.
    for table in ("operator_sessions", "operator_pending_sign_ins", "operator_factors"):
        assert count(cloned_database, table) == 0, table


@pytest.mark.req("CASE-OPS-032")
@pytest.mark.parametrize(
    "path", [ACCEPT, ENROLL, CONFIRM], ids=["acceptance", "authenticator", "confirmation"]
)
def test_a_step_of_an_enrollment_that_waits_for_the_reset_is_refused(
    api: TestClient,
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    invitation = invitation_of(cloned_database, run(cloned_database, create))
    body: dict[str, str] | None = invitation.body()
    if path != ACCEPT:
        post(api, ACCEPT, invitation.body())
        code = code_of(enroll(api))
        body = code if path == CONFIRM else None

    answer = answer_that_waits_for_the_reset(
        cloned_database, monkeypatch, lambda: post(api, path, body)
    )

    assert refusal(answer) == (INVALID_INVITATION if path == ACCEPT else SESSION_REQUIRED)
    assert count(cloned_database, "operator_credentials") == 0
    assert count(cloned_database, "operator_factors") == 0


@pytest.mark.req("CASE-OPS-032")
@pytest.mark.parametrize("path", ["password", "second factor"])
def test_a_step_of_a_sign_in_that_waits_for_the_reset_is_refused(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    if path == "second factor":
        give_password(api)

    def step() -> httpx.Response:
        return give_password(api) if path == "password" else post(api, FACTOR, totp())

    answer = answer_that_waits_for_the_reset(cloned_database, monkeypatch, step)

    assert answer.status_code == 401
    assert not {PENDING_COOKIE, SESSION_COOKIE} & set(answer.cookies)
    assert count(cloned_database, "operator_pending_sign_ins") == 0
    assert count(cloned_database, "operator_sessions") == 0


def answer_that_waits_for_the_reset(
    database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch, send: Callable[[], httpx.Response]
) -> httpx.Response:
    """The answer to a request sent once the reset has written everything but its audit event."""
    answers: list[Future[httpx.Response]] = []

    async def after_a_request(*arguments: Any, **options: Any) -> None:
        answers.append(thread.submit(send))
        wait_for_a_blocked_transaction(database)
        await record_event(*arguments, **options)

    monkeypatch.setattr("app.platform.operators.access_reset.record_event", after_a_request)
    with ThreadPoolExecutor(1) as thread:
        assert reset(database).exit_code == 0
    return answers[0].result()


@pytest.mark.req("CTR-R21")
def test_the_command_line_resets_the_access_and_prints_the_contracts_object(
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "test")
    monkeypatch.setenv("APP_DATABASE_URL", cloned_database.application_url)
    monkeypatch.setenv("APP_BACKOFFICE_URL", "https://backoffice.example.org")

    with pytest.raises(SystemExit) as stopped:
        main(
            ["--json", "operators", "reset", "--email", ADDRESS]
            + ["--operator", "ana.martin", "--reason", "the phone was lost", "--yes"]
        )

    printed = capsys.readouterr()
    document = json.loads(printed.out)
    assert stopped.value.code == 0
    assert set(document) == {
        "ok",
        "dry_run",
        "operator_id",
        "operation_id",
        "expires_at",
        "enrollment_code",
    }
    # The plan goes to the standard error, which a host keeps: no code, no whole address.
    assert "l***@example.org" in printed.err
    assert ADDRESS not in printed.err
    assert document["enrollment_code"] not in printed.err
