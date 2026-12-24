"""Re-authentication by a code sent to the account's address, on a real database (ADR-0070).

It is for an account that has no password. Each test works on its own copy of the migrated
database, with an account and a session written as the owner role, and drives the application's
routes; the code is read in the email the request queued. The sensitive change is a route of
the application: asking for a new address.
"""

import asyncio
import re
import uuid
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.reauthentication import (
    CurrentSession,
    Reauthenticated,
    ReauthenticationRefused,
)
from foundation_auth.reauthentication_code import (
    CodeCheckOutcome,
    CodeRequestOutcome,
    ReauthenticationCodeAsked,
    ReauthenticationCodeEmail,
    SessionEnded,
    SubmittedCode,
    reauthenticate_with_code,
    request_reauthentication_code,
)
from foundation_auth.sign_in import Occasion
from foundation_auth.tokens import issue_token
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.unit_of_work import unit_of_work
from app.main import create_app
from app.platform.accounts.reauthentication_code_routes import answer_for

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

ASK = "/api/auth/reauthenticate/code"
COMPLETE = "/api/auth/reauthenticate/code/complete"
SENSITIVE = "/api/auth/email-change"
CODE = re.compile(r"(?<!\d)\d{8}(?!\d)")
SMALL: dict[str, object] = {
    "rate_limit_reauthentication_code_address_max": 5,
    "rate_limit_reauthentication_code_account_max": 3,
    "rate_limit_reauthenticate_address_max": 5,
    "rate_limit_reauthenticate_account_max": 3,
}


@dataclass(frozen=True)
class Person:
    """An account with a session, and the browser that holds the session."""

    api: TestClient
    account_id: str
    session_id: str
    address: str


def settings_for(database: ClonedDatabase, **changes: object) -> Settings:
    return Settings.model_validate(
        {
            "environment": Environment.TEST,
            "database_url": SecretStr(database.application_url),
            "public_url": "https://app.example.org",
            "enabled_locales": ("en", "fr"),
            "session_cookie_name": "session",
            "session_cookie_secure": False,
            **changes,
        }
    )


@pytest.fixture
def stack(cloned_database: ClonedDatabase) -> Iterator[ExitStack]:
    """The applications a test starts, closed before `cloned_database` drops their database."""
    with ExitStack() as opened:
        yield opened


def new_id() -> str:
    return str(uuid.uuid4())  # noqa: TID251 - a test's own identifier


def browser(
    stack: ExitStack, database: ClonedDatabase, account_id: str, **changes: object
) -> tuple[TestClient, str]:
    """A browser signed in to the account, whose last proof of identity is an hour old."""
    token = issue_token()
    session_id = new_id()
    owner_query(
        database,
        "INSERT INTO sessions (id, account_id, token_hash, transport, reauthenticated_at,"  # noqa: S608
        f" expires_at) VALUES ('{session_id}', '{account_id}', '\\x{token.token_hash.hex()}',"
        " 'cookie', now() - interval '1 hour', now() + interval '1 day')",
    )
    client = stack.enter_context(
        TestClient(create_app(settings_for(database, **changes)), headers=CSRF_PROOF)
    )
    client.cookies.set("session", token.value)
    return client, session_id


def person(stack: ExitStack, database: ClonedDatabase, **changes: object) -> Person:
    """A person whose account was made through a provider: it has no password."""
    account_id = new_id()
    address = f"person-{account_id}@example.org"
    owner_query(
        database,
        "INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{address}', now())",
    )
    owner_query(
        database,
        "INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" ('{new_id()}', '{account_id}', 'https://provider.example.org', '{account_id}')",
    )
    api, session_id = browser(stack, database, account_id, **changes)
    return Person(api=api, account_id=account_id, session_id=session_id, address=address)


def give_password(database: ClonedDatabase, account_id: str) -> None:
    method_id = new_id()
    owner_query(
        database,
        "INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" ('{method_id}', '{account_id}', 'local', '{account_id}')",
    )
    owner_query(
        database,
        "INSERT INTO credentials (sign_in_method_id, password_hash) VALUES"  # noqa: S608
        f" ('{method_id}', '$argon2id$v=19$m=64,t=1,p=1$c2FsdHNhbHQ$aGFzaA')",
    )


def ask(api: TestClient, **body: object) -> httpx.Response:
    response: httpx.Response = api.post(ASK, json=body)
    return response


def submit(api: TestClient, code: str) -> httpx.Response:
    response: httpx.Response = api.post(COMPLETE, json={"code": code})
    return response


def codes_sent(database: ClonedDatabase, address: str) -> list[str]:
    """The codes emailed to an address, oldest first."""
    rows = owner_query(
        database,
        f"SELECT text_body FROM email_outbox WHERE recipient = '{address}' ORDER BY id",  # noqa: S608
    )
    return [CODE.findall(str(body))[0] for (body,) in rows]


def another_than(code: str) -> str:
    return f"{(int(code) + 1) % 10**8:08d}"


def count(database: ClonedDatabase, table: str, where: str = "true") -> int:
    ((total,),) = owner_query(database, f"SELECT count(*) FROM {table} WHERE {where}")  # noqa: S608
    return int(str(total))


def usable_codes(database: ClonedDatabase) -> int:
    return count(database, "auth_tokens", "consumed_at IS NULL AND expires_at > now()")


def has_recent_proof(database: ClonedDatabase, session_id: str) -> bool:
    recent = f"id = '{session_id}' AND reauthenticated_at > now() - interval '1 minute'"
    return count(database, "sessions", recent) == 1


def events(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT action, actor_id::text, details::text FROM auth_events ORDER BY id",
    )


def proved(account_id: str) -> tuple[object, ...]:
    return ("auth.reauthenticated", account_id, '{"method": "email_code"}')


def refused(account_id: str) -> tuple[object, ...]:
    return ("auth.reauthentication_failed", account_id, '{"method": "email_code"}')


def assert_refused(response: httpx.Response, status: int, code: str) -> None:
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert response.headers["cache-control"] == "no-store"


# --- Asking for a code --------------------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-053")
def test_a_request_stores_one_hashed_code_and_sends_it_to_the_accounts_address(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)

    response = ask(someone.api, language="fr")

    assert response.status_code == 202
    assert response.content == b""
    assert response.headers["cache-control"] == "no-store"
    assert owner_query(
        cloned_database,
        "SELECT purpose, account_id::text, email, language, consumed_at,"
        " (expires_at - created_at)::text FROM auth_tokens",
    ) == [
        ("reauthentication_code", someone.account_id, someone.address, None, None, "00:10:00"),
    ]
    ((subject, body),) = owner_query(cloned_database, "SELECT subject, text_body FROM email_outbox")
    (code,) = codes_sent(cloned_database, someone.address)
    assert subject == "Votre code de confirmation pour Application"
    assert "expire dans 10 minutes" in str(body)
    # Stored only as the hash of `stored-formats.md`, computed here by the database.
    stored_as_the_format_says = (
        f"token_hash = sha256(uuid_send('{someone.session_id}') || uuid_send(id)"
        f" || convert_to('{code}', 'UTF8'))"
    )
    assert count(cloned_database, "auth_tokens", stored_as_the_format_says) == 1
    assert not has_recent_proof(cloned_database, someone.session_id)
    assert events(cloned_database) == []


@pytest.mark.req("CASE-AUTH-053")
def test_simultaneous_requests_leave_one_usable_code(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database, rate_limit_reauthentication_code_account_max=8)

    async def ask_together() -> list[httpx.Response]:
        return await asyncio.gather(*(asyncio.to_thread(ask, someone.api) for _ in range(8)))

    answers = asyncio.run(ask_together())

    assert {answer.status_code for answer in answers} == {202}
    assert count(cloned_database, "auth_tokens") == 8
    assert usable_codes(cloned_database) == 1


@pytest.mark.req("CASE-AUTH-053")
def test_an_account_with_a_password_is_asked_for_it_and_gets_no_code(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)
    give_password(cloned_database, someone.account_id)

    assert_refused(ask(someone.api), 403, "password_required")

    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0


@pytest.mark.req("CASE-AUTH-053")
def test_a_language_that_is_not_offered_is_refused_and_sends_nothing(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)

    response = ask(someone.api, language="de")

    assert response.status_code == 422
    assert response.json()["errors"][0]["location"] == ["body", "language"]
    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0


@pytest.mark.req("CASE-AUTH-053")
def test_the_configured_lifetime_is_the_codes_and_the_one_its_email_gives(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database, reauthentication_code_lifetime_seconds=300)

    assert ask(someone.api).status_code == 202

    assert count(cloned_database, "auth_tokens", "expires_at - created_at = '5 minutes'") == 1
    assert count(cloned_database, "email_outbox", "text_body LIKE '%expires in 5 minutes%'") == 1


@pytest.mark.req("CASE-AUTH-053")
def test_without_a_public_address_asking_for_a_code_is_unavailable(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database, public_url=None)

    assert_refused(ask(someone.api), 503, "service_unavailable")

    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0


# --- Submitting it ------------------------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-054")
def test_the_right_code_lets_a_refused_sensitive_change_through_once(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)
    _, other_session = browser(stack, cloned_database, someone.account_id)
    change = {"email": "new-address@example.org"}
    assert_refused(someone.api.post(SENSITIVE, json=change), 403, "reauthentication_required")
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)

    response = submit(someone.api, code)

    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["cache-control"] == "no-store"
    assert has_recent_proof(cloned_database, someone.session_id)
    assert not has_recent_proof(cloned_database, other_session)
    assert usable_codes(cloned_database) == 0
    assert events(cloned_database) == [proved(someone.account_id)]
    assert someone.api.post(SENSITIVE, json=change).status_code == 202

    # Single use: the same code proves nothing a second time.
    assert_refused(submit(someone.api, code), 403, "incorrect_code")
    assert events(cloned_database)[-1] == refused(someone.account_id)


@pytest.mark.req("CASE-AUTH-054")
def test_a_wrong_code_is_refused_and_logged_and_leaves_the_right_one_usable(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)

    assert_refused(submit(someone.api, another_than(code)), 403, "incorrect_code")

    assert not has_recent_proof(cloned_database, someone.session_id)
    assert events(cloned_database) == [refused(someone.account_id)]
    assert submit(someone.api, code).status_code == 204


@pytest.mark.req("CASE-AUTH-054")
@pytest.mark.parametrize(
    "spoil",
    [
        "UPDATE auth_tokens SET expires_at = now() - interval '1 second'",
        "UPDATE accounts SET email = 'moved@example.org'",
    ],
    ids=["expired", "sent to an address the account no longer has"],
)
def test_a_code_that_no_longer_counts_is_refused(
    stack: ExitStack, cloned_database: ClonedDatabase, spoil: str
) -> None:
    someone = person(stack, cloned_database)
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)
    owner_query(cloned_database, spoil)

    assert_refused(submit(someone.api, code), 403, "incorrect_code")

    assert not has_recent_proof(cloned_database, someone.session_id)
    assert events(cloned_database) == [refused(someone.account_id)]


@pytest.mark.req("CASE-AUTH-054")
def test_a_code_replaced_by_a_later_one_is_refused(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)
    ask(someone.api)
    ask(someone.api)
    first, second = codes_sent(cloned_database, someone.address)

    assert_refused(submit(someone.api, first), 403, "incorrect_code")
    assert events(cloned_database) == [refused(someone.account_id)]
    assert submit(someone.api, second).status_code == 204


@pytest.mark.req("CASE-AUTH-054")
def test_a_code_asked_for_from_another_session_or_by_another_account_is_refused(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)
    same_account, _ = browser(stack, cloned_database, someone.account_id)
    stranger = person(stack, cloned_database)
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)

    assert_refused(submit(same_account, code), 403, "incorrect_code")
    assert_refused(submit(stranger.api, code), 403, "incorrect_code")
    assert events(cloned_database) == [refused(someone.account_id), refused(stranger.account_id)]
    assert submit(someone.api, code).status_code == 204


@pytest.mark.req("CASE-AUTH-054")
def test_an_account_that_has_a_password_by_then_is_asked_for_it(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)
    give_password(cloned_database, someone.account_id)

    assert_refused(submit(someone.api, code), 403, "password_required")

    assert not has_recent_proof(cloned_database, someone.session_id)


@pytest.mark.req("CASE-AUTH-054")
def test_of_two_uses_of_a_code_at_the_same_time_one_succeeds(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)
    submitted = SubmittedCode(
        current=CurrentSession(
            session_id=uuid.UUID(someone.session_id),
            account_id=uuid.UUID(someone.account_id),
            reauthenticated_at=None,
        ),
        code=code,
    )

    async def use_it_twice() -> list[CodeCheckOutcome]:
        engine = engine_for(cloned_database)

        async def use_it() -> CodeCheckOutcome:
            async with unit_of_work(engine) as session:
                return await reauthenticate_with_code(
                    session, submitted, Occasion(now=utc_now(), request_id=None)
                )

        try:
            async with unit_of_work(engine) as first:
                outcome = await reauthenticate_with_code(
                    first, submitted, Occasion(now=utc_now(), request_id=None)
                )
                # The second one starts while the first has not committed: it has to wait.
                second = asyncio.create_task(use_it())
                await asyncio.sleep(0.3)
                assert not second.done()
            return [outcome, await second]
        finally:
            await engine.dispose()

    first, second = asyncio.run(use_it_twice())

    assert isinstance(first, Reauthenticated)
    assert isinstance(second, ReauthenticationRefused)


class NoEmail:
    """A port that must not be called."""

    async def queue(self, session: AsyncSession, email: ReauthenticationCodeEmail) -> None:
        pytest.fail("an email was queued")


@pytest.mark.req("CASE-AUTH-053")
@pytest.mark.req("CASE-AUTH-054")
@pytest.mark.parametrize(
    "ending",
    [
        "DELETE FROM sessions",
        "UPDATE sessions SET revoked_at = now()",
        "UPDATE sessions SET expires_at = now() - interval '1 second'",
        "UPDATE accounts SET status = 'being_deleted'",
    ],
    ids=["session deleted", "session revoked", "session expired", "account blocked"],
)
def test_a_session_that_ended_after_the_request_was_read_does_nothing(
    stack: ExitStack, cloned_database: ClonedDatabase, ending: str
) -> None:
    someone = person(stack, cloned_database)
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)
    current = CurrentSession(
        session_id=uuid.UUID(someone.session_id),
        account_id=uuid.UUID(someone.account_id),
        reauthenticated_at=None,
    )
    owner_query(cloned_database, ending)

    async def ask_then_submit() -> tuple[CodeRequestOutcome, CodeCheckOutcome]:
        engine = engine_for(cloned_database)
        try:
            async with unit_of_work(engine) as session:
                asked = await request_reauthentication_code(
                    session,
                    NoEmail(),
                    ReauthenticationCodeAsked(current=current, language="en"),
                    utc_now(),
                )
            async with unit_of_work(engine) as session:
                submitted = await reauthenticate_with_code(
                    session,
                    SubmittedCode(current=current, code=code),
                    Occasion(now=utc_now(), request_id=None),
                )
            return asked, submitted
        finally:
            await engine.dispose()

    asked, submitted = asyncio.run(ask_then_submit())

    assert (asked, submitted) == (SessionEnded(), SessionEnded())
    assert answer_for(asked).status_code == answer_for(submitted).status_code == 401
    assert count(cloned_database, "auth_tokens") == 1
    assert usable_codes(cloned_database) == 1
    assert events(cloned_database) == []


# --- The limits ---------------------------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-055")
def test_codes_asked_for_are_limited_per_account_from_all_its_sessions(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database, **SMALL)
    same_account, _ = browser(stack, cloned_database, someone.account_id, **SMALL)

    answers = [ask(someone.api), ask(same_account), ask(someone.api), ask(same_account)]

    assert [answer.status_code for answer in answers] == [202, 202, 202, 429]
    assert_refused(answers[3], 429, "too_many_requests")
    assert 1 <= int(answers[3].headers["retry-after"]) <= 3600
    assert len(codes_sent(cloned_database, someone.address)) == 3
    # Another account has a count of its own, and submitting a code is counted apart.
    assert ask(person(stack, cloned_database, **SMALL).api).status_code == 202
    last = codes_sent(cloned_database, someone.address)[-1]
    assert submit(someone.api, last).status_code == 204


@pytest.mark.req("CASE-AUTH-055")
def test_over_the_limit_even_the_right_code_is_refused_and_stays_unused(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database, **SMALL)
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)
    for _ in range(3):
        assert_refused(submit(someone.api, another_than(code)), 403, "incorrect_code")

    answer = submit(someone.api, code)

    assert_refused(answer, 429, "too_many_requests")
    assert 1 <= int(answer.headers["retry-after"]) <= 900
    assert usable_codes(cloned_database) == 1
    assert not has_recent_proof(cloned_database, someone.session_id)


@pytest.mark.req("CASE-AUTH-055")
def test_both_requests_are_limited_per_client_address(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    people = [person(stack, cloned_database, **SMALL) for _ in range(6)]

    asked = [ask(someone.api).status_code for someone in people]
    submitted = [submit(someone.api, "00000000").status_code for someone in people]

    assert asked == [202] * 5 + [429]
    assert submitted == [403] * 5 + [429]


@pytest.mark.req("CASE-AUTH-055")
def test_with_the_store_failing_both_requests_answer_503_and_write_nothing(
    stack: ExitStack, cloned_database: ClonedDatabase
) -> None:
    someone = person(stack, cloned_database)
    ask(someone.api)
    (code,) = codes_sent(cloned_database, someone.address)
    owner_query(cloned_database, "ALTER TABLE rate_limit_counters RENAME TO rate_limit_gone")

    assert_refused(ask(someone.api), 503, "service_unavailable")
    assert_refused(submit(someone.api, code), 503, "service_unavailable")

    assert count(cloned_database, "email_outbox") == 1
    assert usable_codes(cloned_database) == 1
    assert not has_recent_proof(cloned_database, someone.session_id)


@pytest.mark.req("CASE-AUTH-055")
@pytest.mark.parametrize(
    ("path", "body", "window"),
    [(ASK, {}, "1 hour"), (COMPLETE, {"code": "00000000"}, "15 minutes")],
    ids=["asking", "submitting"],
)
def test_a_request_whose_own_transaction_fails_is_still_counted(
    stack: ExitStack,
    cloned_database: ClonedDatabase,
    path: str,
    body: dict[str, str],
    window: str,
) -> None:
    someone = person(stack, cloned_database)
    owner_query(cloned_database, "ALTER TABLE auth_tokens RENAME TO auth_tokens_gone")

    with pytest.raises(DBAPIError):
        someone.api.post(path, json=body)

    # One count for the client address and one for the account, committed by a block of their own.
    counted = f"count = 1 AND window_end - window_start = '{window}'"
    assert count(cloned_database, "rate_limit_counters") == 2
    assert count(cloned_database, "rate_limit_counters", counted) == 2


@pytest.mark.req("CASE-AUTH-055")
@pytest.mark.parametrize("operation", ["reauthentication_code", "reauthenticate"])
def test_an_account_limit_above_the_address_limit_stops_the_process_at_start(
    operation: str,
) -> None:
    name = f"rate_limit_{operation}"

    with pytest.raises(ValidationError, match=f"APP_{name.upper()}_ACCOUNT_MAX must not exceed"):
        Settings.model_validate({f"{name}_account_max": 11, f"{name}_address_max": 10})
