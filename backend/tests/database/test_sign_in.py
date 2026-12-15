"""Sign-in and sign-out on a real database: the session, the refusals and the log lines.

Each test works on its own copy of the migrated database and drives the application's routes.
What is read back is read as the owner role.
"""

import re
import uuid
from collections.abc import Iterator

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import (
    PasswordCheck,
    PasswordHashing,
    PasswordHashParameters,
    hash_password,
)
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
SIGN_IN = "/api/auth/sign-in"
SIGN_OUT = "/api/auth/sign-out"
COOKIE = re.compile(r"^(?P<name>[A-Za-z0-9_-]+)=(?P<value>[A-Za-z0-9_-]+);")
# Cheap parameters, so the tests need not wait for a full-cost hash.
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)


def new_address() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
    )
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        yield client


def create_account(
    database: ClonedDatabase, address: str, *, status: str = "active", password: str = PASSPHRASE
) -> str:
    account_id = str(uuid.uuid4())  # noqa: TID251 - a test's own identifier
    method_id = str(uuid.uuid4())  # noqa: TID251
    owner_query(
        database,
        f"INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', '{status}', '{address}', now())",
    )
    owner_query(
        database,
        f"INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" ('{method_id}', '{account_id}', 'local', '{account_id}')",
    )
    owner_query(
        database,
        f"INSERT INTO credentials (sign_in_method_id, password_hash) VALUES"  # noqa: S608
        f" ('{method_id}', '{hash_password(CHEAP, password)}')",
    )
    return account_id


def sessions_of(database: ClonedDatabase, account_id: str) -> int:
    ((total,),) = owner_query(
        database,
        f"SELECT count(*) FROM sessions WHERE account_id = '{account_id}'",  # noqa: S608
    )
    return int(str(total))


def events(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT action, actor_id::text, details::text FROM auth_events ORDER BY occurred_at",
    )


def cookie_value(response: httpx.Response) -> str:
    found = COOKIE.match(response.headers["set-cookie"])
    assert found is not None
    return found.group("value")


def sign_in(api: TestClient, address: str, password: str = PASSPHRASE) -> httpx.Response:
    response: httpx.Response = api.post(SIGN_IN, json={"email": address, "password": password})
    return response


@pytest.mark.req("CASE-AUTH-006")
def test_a_right_password_starts_a_session_and_sets_its_cookie(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)

    response = sign_in(api, f"  {address.upper()} ")

    assert response.status_code == 200
    assert response.json() == {"account_id": account_id, "email": address}
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("session=")
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    assert sessions_of(cloned_database, account_id) == 1
    assert events(cloned_database) == [
        ("auth.sign_in_succeeded", account_id, '{"method": "local"}')
    ]
    # Only the hash of the token is stored.
    token = cookie_value(response)
    assert token not in str(owner_query(cloned_database, "SELECT * FROM sessions"))


@pytest.mark.req("CASE-AUTH-006")
def test_a_wrong_password_an_unknown_address_and_a_blocked_account_are_refused_alike(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    known = new_address()
    blocked = new_address()
    create_account(cloned_database, known)
    create_account(cloned_database, blocked, status="blocked")

    answers = [
        sign_in(api, known, "not the passphrase at all"),
        sign_in(api, new_address()),
        sign_in(api, blocked),
        sign_in(api, "not an address"),
    ]

    for response in answers:
        assert response.status_code == 401
        assert response.json()["code"] == "unauthenticated"
        assert "set-cookie" not in response.headers
    bodies = {
        tuple(sorted((k, str(v)) for k, v in a.json().items() if k != "request_id"))
        for a in answers
    }
    assert len(bodies) == 1
    assert owner_query(cloned_database, "SELECT count(*) FROM sessions") == [(0,)]
    assert [event[0] for event in events(cloned_database)] == ["auth.sign_in_failed"] * 4
    assert all(event[2] == '{"method": "local"}' for event in events(cloned_database))
    assert owner_query(
        cloned_database, "SELECT count(*) FROM auth_events WHERE actor_id IS NULL"
    ) == [(2,)]


@pytest.mark.req("CASE-AUTH-007")
def test_an_unknown_account_costs_the_work_of_a_known_one(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    known, blocked = new_address(), new_address()
    create_account(cloned_database, known)
    create_account(cloned_database, blocked, status="blocked")
    checked: list[str] = []
    real_check = PasswordHashing.check

    async def check(self: PasswordHashing, password: str, stored_hash: str) -> PasswordCheck:
        checked.append("dummy" if stored_hash == self.dummy_hash else "stored")
        return await real_check(self, password, stored_hash)

    monkeypatch.setattr(PasswordHashing, "check", check)

    sign_in(api, known, "wrong password")
    sign_in(api, new_address(), "wrong password")
    sign_in(api, blocked, "wrong password")
    sign_in(api, "not an address", "wrong password")

    # Every refusal verified the password against a hash: the stored one, or the dummy one.
    assert checked == ["stored", "dummy", "dummy", "dummy"]


@pytest.mark.req("CASE-AUTH-006")
def test_signing_in_ends_the_session_the_request_carried(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    first = cookie_value(sign_in(api, address))

    second = api.post(
        SIGN_IN,
        json={"email": address, "password": PASSPHRASE},
        headers={"Cookie": f"session={first}"},
    )

    assert second.status_code == 200
    assert cookie_value(second) != first
    assert sessions_of(cloned_database, account_id) == 1


@pytest.mark.req("CASE-AUTH-006")
def test_an_outdated_hash_is_replaced_at_sign_in(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    ((before,),) = owner_query(cloned_database, "SELECT password_hash FROM credentials")
    outdated = hash_password(
        PasswordHashParameters(memory_kib=32, time_cost=1, parallelism=1), PASSPHRASE
    )
    owner_query(cloned_database, f"UPDATE credentials SET password_hash = '{outdated}'")  # noqa: S608

    assert sign_in(api, address).status_code == 200

    ((after,),) = owner_query(cloned_database, "SELECT password_hash FROM credentials")
    assert "m=64,t=1,p=1" in str(after)
    assert before != after
    assert sign_in(api, address).status_code == 200


@pytest.mark.req("CASE-AUTH-008")
def test_sign_out_deletes_the_session_on_the_server_and_clears_the_cookie(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    other = create_account(cloned_database, new_address())
    sign_in(api, address)
    token = cookie_value(sign_in(api, address))
    owner_query(
        cloned_database,
        f"INSERT INTO sessions (id, account_id, token_hash, transport, expires_at)"  # noqa: S608
        f" VALUES (gen_random_uuid(), '{other}', decode(repeat('ab', 32), 'hex'), 'cookie',"
        f" now() + interval '1 day')",
    )
    assert sessions_of(cloned_database, account_id) == 1

    response = api.post(SIGN_OUT, headers={"Cookie": f"session={token}"})

    assert response.status_code == 204
    assert response.content == b""
    assert "session=;" in response.headers["set-cookie"]
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert sessions_of(cloned_database, account_id) == 0
    assert sessions_of(cloned_database, other) == 1
    assert [event[0] for event in events(cloned_database)][-1] == "auth.sign_out"
    assert events(cloned_database)[-1][2] == "{}"


@pytest.mark.req("CASE-AUTH-008")
def test_signing_out_without_a_session_or_twice_is_not_an_error(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    token = cookie_value(sign_in(api, address))
    headers = {"Cookie": f"session={token}"}

    assert api.post(SIGN_OUT, headers=headers).status_code == 204
    assert api.post(SIGN_OUT, headers=headers).status_code == 204
    assert api.post(SIGN_OUT).status_code == 204
    assert api.post(SIGN_OUT, headers={"Cookie": "session=not-a-token"}).status_code == 204

    assert [event[0] for event in events(cloned_database)].count("auth.sign_out") == 1


def test_a_password_longer_than_the_limit_is_refused_before_any_hash(api: TestClient) -> None:
    response = sign_in(api, new_address(), "x" * 1025)

    assert response.status_code == 422
