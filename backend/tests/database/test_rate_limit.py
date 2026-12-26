"""Rate limiting on a real database: shared counts, failed attempts counted, the refusals (ADR-0085).

Each test works on its own copy of the migrated database and drives the application's routes with
test clients that run the application's start-up. What is read back is read as the owner role.
"""

import asyncio
import uuid
from collections.abc import Iterator
from contextlib import ExitStack

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import (
    PasswordCheck,
    PasswordHashing,
    PasswordHashParameters,
    hash_password,
)
from foundation_auth.rate_limit import (
    Allowed,
    Limited,
    Operation,
    Policy,
    PostgresRateLimitStore,
    check_rate_limits,
    quotas_for,
)
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import ProgrammingError

from app.core.config import Environment, Settings
from app.core.database import create_session_factory
from app.core.unit_of_work import unit_of_work
from app.main import create_app
from app.platform.accounts import email_change_routes, sign_in_routes
from app.platform.tasks import operations

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PUBLIC_URL = "https://app.example.org"
PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
WRONG = "a wrong one"  # a made-up test value
SIGN_IN = "/api/auth/sign-in"
SIGN_UP = "/api/auth/sign-up"
RESET = "/api/auth/password-reset"
REAUTHENTICATE = "/api/auth/reauthenticate"
EMAIL_CHANGE = "/api/auth/email-change"
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
# Small limits, so a test reaches one with a few requests: the pair 3, the email 5, the address 8
# for a sign-in; the account 3, the address 5 for a re-authentication; the new address 2, the
# account 3 for an email change.
SMALL: dict[str, object] = {
    "rate_limit_sign_in_pair_max": 3,
    "rate_limit_sign_in_email_max": 5,
    "rate_limit_sign_in_address_max": 8,
    "rate_limit_sign_up_email_max": 2,
    "rate_limit_sign_up_address_max": 4,
    "rate_limit_reset_email_max": 2,
    "rate_limit_reset_address_max": 4,
    "rate_limit_reauthenticate_account_max": 3,
    "rate_limit_reauthenticate_address_max": 5,
    "rate_limit_email_change_email_max": 2,
    "rate_limit_email_change_account_max": 3,
}


def new_address() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


def settings_for(database: ClonedDatabase, **changes: object) -> Settings:
    return Settings.model_validate(
        {
            "environment": Environment.TEST,
            "database_url": SecretStr(database.application_url),
            "public_url": PUBLIC_URL,
            "argon2_memory_kib": 64,
            "argon2_time_cost": 1,
            "session_cookie_name": "session",
            "session_cookie_secure": False,
            **SMALL,
            **changes,
        }
    )


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with TestClient(create_app(settings_for(cloned_database)), headers=CSRF_PROOF) as client:
        yield client


def create_account(database: ClonedDatabase, address: str) -> str:
    account_id = str(uuid.uuid4())  # noqa: TID251 - a test's own identifier
    method_id = str(uuid.uuid4())  # noqa: TID251
    owner_query(
        database,
        f"INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{address}', now())",
    )
    owner_query(
        database,
        f"INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" ('{method_id}', '{account_id}', 'local', '{account_id}')",
    )
    owner_query(
        database,
        f"INSERT INTO credentials (sign_in_method_id, password_hash) VALUES"  # noqa: S608
        f" ('{method_id}', '{hash_password(CHEAP, PASSPHRASE)}')",
    )
    return account_id


def counters(database: ClonedDatabase) -> list[tuple[str, int]]:
    rows = owner_query(database, "SELECT key, count FROM rate_limit_counters ORDER BY key")
    return [(str(key), int(str(total))) for key, total in rows]


def count(database: ClonedDatabase, table: str, where: str = "true") -> int:
    ((total,),) = owner_query(database, f"SELECT count(*) FROM {table} WHERE {where}")  # noqa: S608
    return int(str(total))


def sign_in(api: TestClient, address: str, password: str = WRONG) -> httpx.Response:
    response: httpx.Response = api.post(SIGN_IN, json={"email": address, "password": password})
    return response


def signed_in(api: TestClient, database: ClonedDatabase) -> str:
    """Sign `api` in to a new account, and return the account's identifier."""
    address = new_address()
    account_id = create_account(database, address)
    assert sign_in(api, address, PASSPHRASE).status_code == 200
    return account_id


def reauthenticate(api: TestClient, password: str = WRONG) -> httpx.Response:
    response: httpx.Response = api.post(REAUTHENTICATE, json={"password": password})
    return response


def reauthentication_counts(database: ClonedDatabase, scope: str) -> list[int]:
    return [
        total for key, total in counters(database) if key.startswith(f"reauthenticate:{scope}:")
    ]


def ask_change(api: TestClient, address: str) -> httpx.Response:
    response: httpx.Response = api.post(EMAIL_CHANGE, json={"email": address})
    return response


def email_change_counts(database: ClonedDatabase, scope: str) -> list[int]:
    prefix = f"email_change:{scope}:"
    return sorted(total for key, total in counters(database) if key.startswith(prefix))


class HashSpy:
    """Counts the password checks of the process, wherever they come from."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.checks = 0
        real_check = PasswordHashing.check
        real_unknown = PasswordHashing.check_unknown_account
        spy = self

        async def check(self: PasswordHashing, password: str, stored_hash: str) -> PasswordCheck:
            spy.checks += 1
            return await real_check(self, password, stored_hash)

        async def unknown(self: PasswordHashing, password: str) -> None:
            spy.checks += 1
            await real_unknown(self, password)

        monkeypatch.setattr(PasswordHashing, "check", check)
        monkeypatch.setattr(PasswordHashing, "check_unknown_account", unknown)


@pytest.mark.req("CASE-AUTH-017")
def test_failed_sign_ins_are_counted_and_the_next_attempt_is_refused_with_a_delay(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    answers = [sign_in(api, address).status_code for _ in range(4)]

    assert answers == [401, 401, 401, 429]
    refused = sign_in(api, address)
    assert refused.status_code == 429
    assert refused.json()["code"] == "too_many_requests"
    assert refused.headers["cache-control"] == "no-store"
    assert 1 <= int(refused.headers["retry-after"]) <= 900
    # The count survives the refusals: five attempts, counted in the pair, the email and the address.
    assert sorted(total for _, total in counters(cloned_database)) == [5, 5, 5]


@pytest.mark.req("CASE-AUTH-017")
def test_an_attempt_that_succeeds_counts_like_one_that_fails(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    answers = [sign_in(api, address, PASSPHRASE).status_code for _ in range(4)]

    assert answers == [200, 200, 200, 429]


@pytest.mark.req("CASE-AUTH-017")
def test_the_email_is_counted_whatever_the_case_and_another_email_is_not_affected(
    api: TestClient,
) -> None:
    address = new_address()
    for _ in range(3):
        sign_in(api, address)

    assert sign_in(api, f"  {address.upper()} ").status_code == 429
    assert sign_in(api, new_address()).status_code == 401


@pytest.mark.req("CASE-AUTH-017")
def test_a_refused_attempt_hashes_nothing(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    for _ in range(3):
        sign_in(api, address)
    spy = HashSpy(monkeypatch)

    refused = sign_in(api, address, PASSPHRASE)

    assert refused.status_code == 429
    assert spy.checks == 0
    assert count(cloned_database, "sessions") == 0


@pytest.mark.req("CASE-AUTH-017")
def test_two_copies_of_the_application_share_the_count(
    cloned_database: ClonedDatabase,
) -> None:
    address = new_address()
    with ExitStack() as stack:
        copies = [
            stack.enter_context(
                TestClient(create_app(settings_for(cloned_database)), headers=CSRF_PROOF)
            )
            for _ in range(2)
        ]

        answers = [sign_in(copies[turn % 2], address).status_code for turn in range(5)]

    # Three attempts pass, split between the copies, and the fourth and fifth are refused.
    assert answers == [401, 401, 401, 429, 429]


@pytest.mark.req("CASE-AUTH-017")
def test_simultaneous_attempts_through_many_connections_never_pass_the_limit(
    cloned_database: ClonedDatabase,
) -> None:
    policy = Policy(window_seconds=3600, address_max=100, identifier_max=100, pair_max=7)
    quotas = quotas_for(Operation.SIGN_IN, policy, b"a secret", "203.0.113.7", "ada@example.org")

    async def attempt(engine: object) -> bool:
        async with unit_of_work(engine) as session:  # type: ignore[arg-type]
            decision = await check_rate_limits(session, PostgresRateLimitStore(2000), quotas)
        return isinstance(decision, Allowed)

    async def run() -> list[bool]:
        # Two engines, as two copies of the application have.
        engines = [engine_for(cloned_database), engine_for(cloned_database)]
        try:
            return await asyncio.gather(*(attempt(engines[n % 2]) for n in range(40)))
        finally:
            for engine in engines:
                await engine.dispose()

    results = asyncio.run(run())

    assert results.count(True) == 7
    assert sorted(total for _, total in counters(cloned_database)) == [40, 40, 40]


@pytest.mark.req("CASE-AUTH-017")
def test_attempts_from_one_address_with_a_different_email_each_time_write_a_bounded_number_of_rows(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    for _ in range(40):
        sign_in(api, new_address())

    # The address limit is 8: its own row, and a row of the email and one of the pair for each of
    # the attempts it let through.
    assert len(counters(cloned_database)) <= 1 + 2 * 8
    assert sign_in(api, new_address()).status_code == 429


@pytest.mark.req("CASE-AUTH-017")
def test_a_forged_forwarding_header_does_not_change_the_key(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    for number in range(3):
        api.post(
            SIGN_IN,
            json={"email": address, "password": WRONG},
            headers={"X-Forwarded-For": f"203.0.113.{number}", "Forwarded": "for=198.51.100.1"},
        )

    refused = api.post(
        SIGN_IN,
        json={"email": address, "password": WRONG},
        headers={"X-Forwarded-For": "192.0.2.77"},
    )

    assert refused.status_code == 429
    # One address row, whatever the header said.
    assert count(cloned_database, "rate_limit_counters", "key LIKE 'sign_in:address:%'") == 1


@pytest.mark.req("CASE-AUTH-017")
def test_the_counters_hold_no_address_and_no_email_in_clear(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    sign_in(api, address)

    keys = [key for key, _ in counters(cloned_database)]

    assert len(keys) == 3
    assert all(address not in key and "example.org" not in key for key in keys)


@pytest.mark.req("CASE-AUTH-017")
@pytest.mark.parametrize(("route", "operation"), [(SIGN_UP, "sign_up"), (RESET, "password_reset")])
def test_over_the_email_limit_the_answer_is_the_neutral_one_and_nothing_is_sent(
    api: TestClient, cloned_database: ClonedDatabase, route: str, operation: str
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    answers = [api.post(route, json={"email": address}) for _ in range(4)]

    assert [(a.status_code, a.content) for a in answers] == [(202, b"")] * 4
    # The two requests under the limit queued an email each, the two over it nothing.
    assert count(cloned_database, "email_outbox", f"recipient = '{address}'") == 2
    assert (
        count(cloned_database, "rate_limit_counters", f"key LIKE '{operation}:identifier:%'") == 1
    )


@pytest.mark.req("CASE-AUTH-017")
@pytest.mark.parametrize("route", [SIGN_UP, RESET])
def test_over_the_address_limit_the_request_is_refused_with_a_delay_and_sends_nothing(
    api: TestClient, cloned_database: ClonedDatabase, route: str
) -> None:
    answers = [api.post(route, json={"email": new_address()}) for _ in range(5)]

    assert [answer.status_code for answer in answers] == [202, 202, 202, 202, 429]
    assert answers[4].json()["code"] == "too_many_requests"
    assert 1 <= int(answers[4].headers["retry-after"]) <= 3600
    assert count(cloned_database, "email_outbox") <= 4


@pytest.mark.req("CASE-AUTH-017")
def test_each_operation_has_its_own_quota(api: TestClient) -> None:
    address = new_address()
    for _ in range(4):
        api.post(RESET, json={"email": address})

    # The reset requests of this email did not use up its sign-in quota.
    assert sign_in(api, address).status_code == 401


@pytest.mark.req("CASE-AUTH-039")
def test_a_reauthentication_over_the_account_limit_is_refused_hashes_nothing_and_stays_counted(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id = signed_in(api, cloned_database)
    owner_query(
        cloned_database,
        "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'",
    )
    assert [reauthenticate(api).status_code for _ in range(3)] == [403, 403, 403]
    spy = HashSpy(monkeypatch)

    refused = [reauthenticate(api, PASSPHRASE), reauthenticate(api, PASSPHRASE)]

    for answer in refused:
        assert answer.status_code == 429
        assert answer.json()["code"] == "too_many_requests"
        assert answer.headers["cache-control"] == "no-store"
        assert 1 <= int(answer.headers["retry-after"]) <= 900
    assert spy.checks == 0
    # The three attempts under the limit and the two refused ones, for the address and the account.
    assert reauthentication_counts(cloned_database, "address") == [5]
    assert reauthentication_counts(cloned_database, "identifier") == [5]
    assert (
        count(
            cloned_database,
            "sessions",
            f"account_id = '{account_id}' AND reauthenticated_at > now() - interval '1 minute'",
        )
        == 0
    )
    assert count(cloned_database, "auth_events", "action = 'auth.reauthentication_failed'") == 3
    assert count(cloned_database, "auth_events", "action = 'auth.reauthenticated'") == 0


@pytest.mark.req("CASE-AUTH-039")
def test_right_passwords_count_too_and_every_session_of_the_account_shares_the_count(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    with TestClient(api.app, headers=CSRF_PROOF) as elsewhere:
        for client in (api, elsewhere):
            assert sign_in(client, address, PASSPHRASE).status_code == 200

        answers = [
            reauthenticate(client, PASSPHRASE).status_code
            for client in (api, elsewhere, api, elsewhere)
        ]

    assert answers == [204, 204, 204, 429]


@pytest.mark.req("CASE-AUTH-039")
def test_another_account_and_the_sign_in_are_not_affected_by_a_limited_reauthentication(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    sign_in(api, address, PASSPHRASE)
    assert [reauthenticate(api).status_code for _ in range(4)] == [403, 403, 403, 429]

    with TestClient(api.app, headers=CSRF_PROOF) as other:
        signed_in(other, cloned_database)
        assert reauthenticate(other, PASSPHRASE).status_code == 204
        # The sign-in, a proof of identity too, has its own quota.
        assert sign_in(api, address, PASSPHRASE).status_code == 200


@pytest.mark.req("CASE-AUTH-039")
def test_a_reauthentication_of_an_account_with_no_password_is_limited_before_the_dummy_hash(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(api, cloned_database)
    owner_query(cloned_database, "DELETE FROM credentials")
    assert [reauthenticate(api).status_code for _ in range(3)] == [403, 403, 403]
    spy = HashSpy(monkeypatch)

    refused = reauthenticate(api)

    assert refused.status_code == 429
    assert spy.checks == 0


@pytest.mark.req("CASE-AUTH-039")
def test_reauthentications_of_several_accounts_from_one_address_are_limited_together(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(api, cloned_database)
    for _ in range(3):
        reauthenticate(api)
    with TestClient(api.app, headers=CSRF_PROOF) as other:
        signed_in(other, cloned_database)
        assert [reauthenticate(other).status_code for _ in range(2)] == [403, 403]
        spy = HashSpy(monkeypatch)

        refused = reauthenticate(other, PASSPHRASE)

    assert refused.status_code == 429
    assert spy.checks == 0
    # Over the address limit, the account is not counted.
    assert reauthentication_counts(cloned_database, "address") == [6]
    assert sorted(reauthentication_counts(cloned_database, "identifier")) == [2, 3]


@pytest.mark.req("CASE-AUTH-039")
def test_a_reauthentication_with_no_usable_session_is_not_counted(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    answers = [reauthenticate(api).status_code for _ in range(6)]

    assert answers == [401] * 6
    assert counters(cloned_database) == []


@pytest.mark.req("CASE-AUTH-018")
def test_with_the_store_failing_a_reauthentication_answers_503_and_hashes_nothing(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in(api, cloned_database)
    owner_query(cloned_database, "ALTER TABLE rate_limit_counters RENAME TO rate_limit_gone")
    spy = HashSpy(monkeypatch)

    refused = reauthenticate(api, PASSPHRASE)

    assert refused.status_code == 503
    assert refused.json()["code"] == "service_unavailable"
    assert spy.checks == 0
    assert count(cloned_database, "auth_events", "action = 'auth.reauthenticated'") == 0
    assert count(cloned_database, "auth_events", "action = 'auth.reauthentication_failed'") == 0


@pytest.mark.req("CASE-AUTH-051")
def test_an_email_change_over_the_account_limit_is_refused_sends_nothing_and_stays_counted(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    over = new_address()
    with TestClient(api.app, headers=CSRF_PROOF) as elsewhere:
        for client in (api, elsewhere):
            assert sign_in(client, address, PASSPHRASE).status_code == 200
        # Every session of the account shares the count.
        allowed = [ask_change(client, new_address()) for client in (api, elsewhere, api)]

        refused = [ask_change(client, over) for client in (elsewhere, api)]

    assert [answer.status_code for answer in allowed] == [202, 202, 202]
    for answer in refused:
        assert answer.status_code == 429
        assert answer.json()["code"] == "too_many_requests"
        assert answer.headers["cache-control"] == "no-store"
        assert 1 <= int(answer.headers["retry-after"]) <= 3600
    assert email_change_counts(cloned_database, "account") == [5]
    # Over the account limit, the new address is not counted.
    assert email_change_counts(cloned_database, "identifier") == [1, 1, 1]
    # Two emails for each of the three allowed requests, and nothing for the refused ones.
    assert count(cloned_database, "email_outbox") == 6
    assert count(cloned_database, "email_outbox", f"recipient = '{over}'") == 0
    assert count(cloned_database, "auth_tokens", f"email = '{over}'") == 0
    assert count(cloned_database, "auth_events", "action = 'auth.email_change_requested'") == 3
    # The last allowed link is still the usable one.
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 1


@pytest.mark.req("CASE-AUTH-051")
def test_an_email_change_over_the_limit_of_the_new_address_gets_the_usual_answer_and_sends_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    wanted = new_address()
    allowed = [ask_change(api, wanted), ask_change(api, wanted)]
    with TestClient(api.app, headers=CSRF_PROOF) as other:
        signed_in(other, cloned_database)
        # An earlier link of the account that will be limited: it stays usable.
        assert ask_change(other, new_address()).status_code == 202
        before = count(cloned_database, "email_outbox")

        limited = ask_change(other, f"  {wanted.upper()} ")

    assert {
        (a.status_code, a.content, a.headers["cache-control"]) for a in [*allowed, limited]
    } == {(202, b"", "no-store")}
    assert "retry-after" not in limited.headers
    assert before == 6
    assert count(cloned_database, "email_outbox") == before
    assert count(cloned_database, "email_outbox", f"recipient = '{wanted}'") == 2
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 2
    assert count(cloned_database, "auth_events", "action = 'auth.email_change_requested'") == 3
    assert email_change_counts(cloned_database, "account") == [2, 2]
    assert email_change_counts(cloned_database, "identifier") == [1, 3]


@pytest.mark.req("CASE-AUTH-051")
def test_an_email_change_to_an_address_that_has_an_account_is_counted_like_any_other(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    taken = new_address()
    create_account(cloned_database, taken)

    answers = [ask_change(api, taken).status_code for _ in range(4)]

    assert answers == [202, 202, 202, 429]
    assert email_change_counts(cloned_database, "identifier") == [3]
    assert count(cloned_database, "email_outbox") == 0


@pytest.mark.req("CASE-AUTH-051")
def test_an_email_change_refused_before_the_limiter_is_not_counted(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    no_session = ask_change(api, new_address())
    signed_in(api, cloned_database)
    bad_address = ask_change(api, "no-at-sign")
    bad_language = api.post(EMAIL_CHANGE, json={"email": new_address(), "language": "de"})
    owner_query(
        cloned_database,
        "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'",
    )
    old_proof = ask_change(api, new_address())

    answers = [no_session, bad_address, bad_language, old_proof]
    assert [answer.status_code for answer in answers] == [401, 422, 422, 403]
    assert email_change_counts(cloned_database, "account") == []
    assert email_change_counts(cloned_database, "identifier") == []


@pytest.mark.req("CASE-AUTH-051")
def test_an_email_change_over_the_limit_leaves_another_account_alone(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    assert [ask_change(api, new_address()).status_code for _ in range(4)] == [202, 202, 202, 429]

    with TestClient(api.app, headers=CSRF_PROOF) as other:
        signed_in(other, cloned_database)
        wanted = new_address()
        assert ask_change(other, wanted).status_code == 202

    assert count(cloned_database, "email_outbox", f"recipient = '{wanted}'") == 1


@pytest.mark.req("CASE-AUTH-051")
def test_an_email_change_whose_own_transaction_is_canceled_is_still_counted(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing(*_: object) -> None:
        message = "the email change's own block fails"
        raise RuntimeError(message)

    signed_in(api, cloned_database)
    monkeypatch.setattr(email_change_routes, "request_email_change", failing)

    with pytest.raises(RuntimeError):
        ask_change(api, new_address())

    assert email_change_counts(cloned_database, "account") == [1]
    assert email_change_counts(cloned_database, "identifier") == [1]


@pytest.mark.req("CASE-AUTH-018")
def test_in_production_without_a_secret_an_email_change_answers_503_and_sends_nothing(
    cloned_database: ClonedDatabase,
) -> None:
    settings = settings_for(cloned_database)
    application = create_app(settings)
    with TestClient(application, headers=CSRF_PROOF) as client:
        signed_in(client, cloned_database)
        # Signing in is limited too, so the secret goes missing once the session exists.
        application.state.settings = settings.model_copy(
            update={"environment": Environment.PRODUCTION}
        )

        refused = ask_change(client, new_address())

    assert refused.status_code == 503
    assert refused.json()["code"] == "service_unavailable"
    assert count(cloned_database, "email_outbox") == 0
    assert count(cloned_database, "auth_tokens") == 0


@pytest.mark.req("CASE-AUTH-018")
def test_with_the_store_failing_an_email_change_answers_503_and_sends_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    owner_query(cloned_database, "ALTER TABLE rate_limit_counters RENAME TO rate_limit_gone")

    refused = ask_change(api, new_address())

    assert refused.status_code == 503
    assert refused.json()["code"] == "service_unavailable"
    assert count(cloned_database, "email_outbox") == 0
    assert count(cloned_database, "auth_tokens") == 0


@pytest.mark.req("CASE-AUTH-018")
def test_with_the_store_failing_the_routes_answer_503_and_hash_nothing(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner_query(cloned_database, "ALTER TABLE rate_limit_counters RENAME TO rate_limit_gone")
    spy = HashSpy(monkeypatch)
    address = new_address()
    create_account(cloned_database, address)

    answers = [
        sign_in(api, address, PASSPHRASE),
        api.post(SIGN_UP, json={"email": new_address()}),
        api.post(RESET, json={"email": address}),
    ]

    assert [answer.status_code for answer in answers] == [503, 503, 503]
    assert {answer.json()["code"] for answer in answers} == {"service_unavailable"}
    assert spy.checks == 0
    assert count(cloned_database, "sessions") == 0
    assert count(cloned_database, "email_outbox") == 0


@pytest.mark.req("CASE-AUTH-018")
def test_in_production_without_a_secret_the_routes_answer_503(
    cloned_database: ClonedDatabase,
) -> None:
    settings = settings_for(
        cloned_database,
        environment=Environment.PRODUCTION,
        session_cookie_name="__Host-session",
        session_cookie_secure=True,
    )
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        refused = sign_in(client, new_address())

    assert refused.status_code == 503
    assert refused.json()["code"] == "service_unavailable"
    assert counters(cloned_database) == []


@pytest.mark.req("CASE-AUTH-018")
@pytest.mark.parametrize(
    "changes",
    [
        {"rate_limit_sign_in_pair_max": 6},  # above the account limit (5)
        {"rate_limit_sign_in_email_max": 9},  # above the address limit (8)
        {"rate_limit_secret": SecretStr("short")},
        {"rate_limit_secret": SecretStr("")},
        {"rate_limit_timeout_seconds": 0.0001},
        {"rate_limit_sign_up_email_max": 5},  # above its address limit (4)
        {"rate_limit_reset_email_max": 5},
        {"rate_limit_reauthenticate_account_max": 6},  # above its address limit (5)
        {"rate_limit_reauthenticate_account_max": 2},  # too strict, as the pair below
        {"rate_limit_email_change_email_max": 4},  # above its account limit (3)
        {"rate_limit_email_change_email_max": 0},
        {"rate_limit_sign_in_pair_max": 2},  # too strict: a person mistyping would be locked out
        {"rate_limit_sign_in_window_seconds": 0},
        {"rate_limit_sign_in_window_seconds": 86401},
    ],
)
def test_limits_out_of_order_or_out_of_range_stop_the_process_at_start(
    changes: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({**SMALL, **changes})


@pytest.mark.req("CASE-AUTH-017")
def test_the_purge_removes_only_windows_that_ended_a_day_ago(
    cloned_database: ClonedDatabase,
) -> None:
    owner_query(
        cloned_database,
        "INSERT INTO rate_limit_counters (key, window_start, window_end, count) VALUES"
        " ('old', now() - interval '26 hours', now() - interval '25 hours', 1),"
        " ('recent', now() - interval '3 hours', now() - interval '2 hours', 1),"
        " ('running', now() - interval '1 hour', now() + interval '1 hour', 1)",
    )

    async def purge() -> int:
        engine = engine_for(cloned_database)
        try:
            async with unit_of_work(engine) as session:
                result = await session.connection()
                row = await result.exec_driver_sql("SELECT purge_rate_limit_counters(100)")
                return int(row.scalar_one())
        finally:
            await engine.dispose()

    assert asyncio.run(purge()) == 1
    assert [key for key, _ in counters(cloned_database)] == ["recent", "running"]


@pytest.mark.req("CASE-AUTH-017")
def test_the_application_role_cannot_delete_a_counter_but_through_the_purge(
    cloned_database: ClonedDatabase,
) -> None:
    async def delete() -> None:
        engine = engine_for(cloned_database)
        try:
            async with unit_of_work(engine) as session:
                connection = await session.connection()
                await connection.exec_driver_sql("DELETE FROM rate_limit_counters")
        finally:
            await engine.dispose()

    with pytest.raises(ProgrammingError):
        asyncio.run(delete())


@pytest.mark.req("CASE-AUTH-017")
def test_a_new_window_starts_the_count_again_and_the_delay_is_the_time_to_its_end(
    cloned_database: ClonedDatabase,
) -> None:
    policy = Policy(window_seconds=3600, address_max=1, identifier_max=1)
    quotas = quotas_for(Operation.PASSWORD_RESET, policy, b"a secret", "203.0.113.7", None)

    async def attempt() -> object:
        engine = engine_for(cloned_database)
        try:
            async with unit_of_work(engine) as session:
                return await check_rate_limits(session, PostgresRateLimitStore(2000), quotas)
        finally:
            await engine.dispose()

    assert asyncio.run(attempt()) == Allowed()
    refused = asyncio.run(attempt())
    assert isinstance(refused, Limited)
    assert 1 <= refused.retry_after_seconds <= 3600
    # Moving the window a day back is what its end passing looks like: the same key counts again.
    owner_query(
        cloned_database,
        "UPDATE rate_limit_counters SET window_start = window_start - interval '1 day',"
        " window_end = window_end - interval '1 day'",
    )
    assert asyncio.run(attempt()) == Allowed()


@pytest.mark.req("CASE-AUTH-017")
def test_the_daily_task_purges_in_batches_and_only_what_ended_a_day_ago(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(operations, "PURGE_BATCH_SIZE", 2)
    owner_query(
        cloned_database,
        "INSERT INTO rate_limit_counters (key, window_start, window_end, count)"
        " SELECT 'old-' || n, now() - interval '30 hours', now() - interval '29 hours', 1"
        " FROM generate_series(1, 5) AS n",
    )
    owner_query(
        cloned_database,
        "INSERT INTO rate_limit_counters (key, window_start, window_end, count) VALUES"
        " ('running', now() - interval '1 hour', now() + interval '1 hour', 1)",
    )

    async def purge() -> int:
        engine = engine_for(cloned_database)
        try:
            return await operations.purge_rate_limit_counters_in_batches(
                create_session_factory(engine)
            )
        finally:
            await engine.dispose()

    assert asyncio.run(purge()) == 5
    assert [key for key, _ in counters(cloned_database)] == ["running"]


@pytest.mark.req("CASE-AUTH-017")
def test_a_sign_in_whose_own_transaction_is_canceled_is_still_counted(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing(*_: object) -> None:
        message = "the sign-in's own block fails"
        raise RuntimeError(message)

    monkeypatch.setattr(sign_in_routes, "record_sign_in_failed", failing)

    with pytest.raises(RuntimeError):
        sign_in(api, new_address())

    # The count was committed by its own block, before the one that failed.
    assert sorted(total for _, total in counters(cloned_database)) == [1, 1, 1]
