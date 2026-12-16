"""Sign out everywhere on a real database: every session of the account ends, no other account's.

Each test works on its own copy of the migrated database and drives the application's routes with
a test client that runs the application's start-up. What is read back is read as the owner role.
"""

import uuid
from collections.abc import Iterator

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordHashParameters, hash_password
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
SIGN_IN = "/api/auth/sign-in"
SIGN_OUT_EVERYWHERE = "/api/auth/sign-out-everywhere"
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


def add_session(database: ClonedDatabase, account_id: str, token_byte: str) -> None:
    """A session of another device, with a token the tests never use."""
    owner_query(
        database,
        f"INSERT INTO sessions (id, account_id, token_hash, transport, expires_at)"  # noqa: S608
        f" VALUES (gen_random_uuid(), '{account_id}', decode(repeat('{token_byte}', 32), 'hex'),"
        f" 'cookie', now() + interval '1 day')",
    )


def sessions_of(database: ClonedDatabase, account_id: str) -> int:
    ((total,),) = owner_query(
        database,
        f"SELECT count(*) FROM sessions WHERE account_id = '{account_id}'",  # noqa: S608
    )
    return int(str(total))


def events(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT action, actor_id::text, details::text FROM auth_events"
        " WHERE action = 'auth.sign_out_everywhere' ORDER BY occurred_at",
    )


def sign_in(api: TestClient, address: str) -> httpx.Response:
    response: httpx.Response = api.post(SIGN_IN, json={"email": address, "password": PASSPHRASE})
    assert response.status_code == 200
    return response


@pytest.mark.req("CASE-AUTH-015")
def test_every_session_of_the_account_ends_and_no_other_account_s(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    other = create_account(cloned_database, new_address())
    add_session(cloned_database, account_id, "ab")
    add_session(cloned_database, account_id, "cd")
    add_session(cloned_database, other, "ef")
    sign_in(api, address)
    assert sessions_of(cloned_database, account_id) == 3

    response = api.post(SIGN_OUT_EVERYWHERE)

    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["cache-control"] == "no-store"
    assert "session=;" in response.headers["set-cookie"]
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert sessions_of(cloned_database, account_id) == 0
    assert sessions_of(cloned_database, other) == 1
    assert events(cloned_database) == [("auth.sign_out_everywhere", account_id, "{}")]


@pytest.mark.req("CASE-AUTH-015")
def test_the_session_that_asked_cannot_be_used_again(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    sign_in(api, address)
    token = api.cookies["session"]

    assert api.post(SIGN_OUT_EVERYWHERE).status_code == 204

    again = api.post(SIGN_OUT_EVERYWHERE, headers={"Cookie": f"session={token}"})
    assert again.status_code == 401
    assert again.json()["code"] == "unauthenticated"
    assert len(events(cloned_database)) == 1


@pytest.mark.req("CASE-AUTH-015")
def test_a_request_with_no_usable_session_is_refused_and_ends_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = create_account(cloned_database, new_address())
    add_session(cloned_database, account_id, "ab")

    no_cookie = api.post(SIGN_OUT_EVERYWHERE)
    unknown = api.post(SIGN_OUT_EVERYWHERE, headers={"Cookie": "session=not-a-token"})

    for refused in (no_cookie, unknown):
        assert refused.status_code == 401
        assert refused.json()["code"] == "unauthenticated"
        assert refused.headers["cache-control"] == "no-store"
    assert sessions_of(cloned_database, account_id) == 1
    assert events(cloned_database) == []
