"""Recent re-authentication on a real database: a sensitive change is refused, then accepted.

The application has no sensitive route yet (the email change comes next), so each test mounts one
on its own copy of the application, guarded by the dependency a real one will declare. What is
read back is read as the owner role.
"""

import re
import uuid
from collections.abc import Iterator
from typing import Annotated

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordHashParameters, hash_password
from foundation_auth.reauthentication import CurrentSession
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.main import create_app
from app.platform.accounts.api import require_recent_authentication

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
OTHER = "not the passphrase of the tests"  # noqa: S105 - a made-up test value
SIGN_IN = "/api/auth/sign-in"
REAUTHENTICATE = "/api/auth/reauthenticate"
SENSITIVE = "/api/test/sensitive"
COOKIE = re.compile(r"^(?P<name>[A-Za-z0-9_-]+)=(?P<value>[A-Za-z0-9_-]+);")
# Cheap parameters, so the tests need not wait for a full-cost hash.
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)


def new_address() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


def mount_sensitive_route(application: FastAPI) -> None:
    async def change(
        current: Annotated[CurrentSession, Depends(require_recent_authentication)],
    ) -> dict[str, str]:
        return {"account_id": str(current.account_id)}

    application.post(SENSITIVE, operation_id="test_sensitive")(change)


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
    application = create_app(settings)
    mount_sensitive_route(application)
    with TestClient(application, headers=CSRF_PROOF) as client:
        yield client


def create_account(database: ClonedDatabase, address: str, *, status: str = "active") -> str:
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
        f" ('{method_id}', '{hash_password(CHEAP, PASSPHRASE)}')",
    )
    return account_id


def age_the_proof(database: ClonedDatabase, account_id: str, interval: str) -> None:
    owner_query(
        database,
        f"UPDATE sessions SET reauthenticated_at = now() - interval '{interval}'"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )


def proof_of(database: ClonedDatabase, account_id: str) -> list[str]:
    rows = owner_query(
        database,
        "SELECT (now() - reauthenticated_at) < interval '1 minute' FROM sessions"  # noqa: S608
        f" WHERE account_id = '{account_id}' ORDER BY created_at",
    )
    return [str(recent) for (recent,) in rows]


def events(database: ClonedDatabase, action: str) -> list[tuple[str, str]]:
    rows = owner_query(
        database,
        f"SELECT actor_id::text, details::text FROM auth_events WHERE action = '{action}'",  # noqa: S608
    )
    return [(str(actor), str(details)) for actor, details in rows]


def sign_in(api: TestClient, address: str) -> httpx.Response:
    response: httpx.Response = api.post(SIGN_IN, json={"email": address, "password": PASSPHRASE})
    assert response.status_code == 200
    return response


def reauthenticate(api: TestClient, password: str) -> httpx.Response:
    response: httpx.Response = api.post(REAUTHENTICATE, json={"password": password})
    return response


@pytest.mark.req("CASE-SESSION-008")
def test_a_request_with_no_usable_session_is_refused_as_unauthenticated(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    no_cookie = api.post(SENSITIVE)
    api.cookies.set("session", "A" * 43)
    unknown_token = api.post(SENSITIVE)

    for refused in (no_cookie, unknown_token):
        assert refused.status_code == 401
        assert refused.json()["code"] == "unauthenticated"
        assert refused.headers["cache-control"] == "no-store"


@pytest.mark.req("CASE-SESSION-008")
def test_a_sensitive_change_is_refused_without_a_recent_sign_in_then_accepted_after_it(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    sign_in(api, address)

    # The sign-in is a proof.
    fresh = api.post(SENSITIVE)
    assert fresh.status_code == 200
    assert fresh.json() == {"account_id": account_id}

    age_the_proof(cloned_database, account_id, "11 minutes")
    stale = api.post(SENSITIVE)
    assert stale.status_code == 403
    assert stale.json()["code"] == "reauthentication_required"
    assert stale.headers["cache-control"] == "no-store"

    assert reauthenticate(api, PASSPHRASE).status_code == 204
    assert api.post(SENSITIVE).status_code == 200


@pytest.mark.req("CASE-SESSION-008")
def test_a_session_past_its_idle_lifetime_is_refused_as_unauthenticated(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    sign_in(api, address)
    owner_query(
        cloned_database,
        "UPDATE sessions SET last_seen_at = now() - interval '15 days'"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )

    refused = api.post(SENSITIVE)

    assert refused.status_code == 401
    assert refused.json()["code"] == "unauthenticated"


@pytest.mark.req("CASE-SESSION-008")
def test_the_session_of_an_account_that_may_not_sign_in_is_refused(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    sign_in(api, address)
    owner_query(
        cloned_database,
        f"UPDATE accounts SET status = 'blocked' WHERE id = '{account_id}'",  # noqa: S608
    )

    assert api.post(SENSITIVE).status_code == 401
    assert reauthenticate(api, PASSPHRASE).status_code == 401


@pytest.mark.req("CASE-SESSION-002")
def test_a_session_in_use_has_its_last_seen_instant_updated_when_it_is_due(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    sign_in(api, address)
    owner_query(
        cloned_database,
        "UPDATE sessions SET last_seen_at = now() - interval '1 hour'"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )

    assert api.post(SENSITIVE).status_code == 200

    ((moved,),) = owner_query(
        cloned_database,
        f"SELECT now() - last_seen_at < interval '1 minute' FROM sessions"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )
    assert moved is True


@pytest.mark.req("CASE-AUTH-012")
def test_the_right_password_makes_the_proof_of_that_session_recent_and_is_logged(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    sign_in(api, address)
    age_the_proof(cloned_database, account_id, "1 hour")
    other_address = new_address()
    other_id = create_account(cloned_database, other_address)
    with TestClient(api.app, headers=CSRF_PROOF) as other:
        sign_in(other, other_address)
        age_the_proof(cloned_database, other_id, "1 hour")

        response = reauthenticate(api, PASSPHRASE)

        assert response.status_code == 204
        assert response.content == b""
        assert response.headers["cache-control"] == "no-store"
        assert proof_of(cloned_database, account_id) == ["True"]
        assert proof_of(cloned_database, other_id) == ["False"]
    assert events(cloned_database, "auth.reauthenticated") == [(account_id, '{"method": "local"}')]
    assert events(cloned_database, "auth.reauthentication_failed") == []


@pytest.mark.req("CASE-AUTH-012")
def test_a_wrong_password_leaves_the_proof_stale_and_is_logged(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    sign_in(api, address)
    age_the_proof(cloned_database, account_id, "1 hour")

    response = reauthenticate(api, OTHER)

    assert response.status_code == 403
    assert response.json()["code"] == "incorrect_password"
    assert response.headers["cache-control"] == "no-store"
    assert proof_of(cloned_database, account_id) == ["False"]
    assert api.post(SENSITIVE).status_code == 403
    assert events(cloned_database, "auth.reauthentication_failed") == [
        (account_id, '{"method": "local"}')
    ]
    assert events(cloned_database, "auth.reauthenticated") == []


@pytest.mark.req("CASE-AUTH-012")
def test_an_account_with_no_password_is_refused_like_a_wrong_password(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    sign_in(api, address)
    owner_query(
        cloned_database,
        "DELETE FROM credentials WHERE sign_in_method_id IN"  # noqa: S608
        f" (SELECT id FROM sign_in_methods WHERE account_id = '{account_id}')",
    )

    response = reauthenticate(api, PASSPHRASE)

    assert response.status_code == 403
    assert response.json()["code"] == "incorrect_password"
    assert len(events(cloned_database, "auth.reauthentication_failed")) == 1


@pytest.mark.req("CASE-AUTH-012")
def test_a_request_with_no_session_is_refused_and_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    response = reauthenticate(api, PASSPHRASE)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    assert events(cloned_database, "auth.reauthentication_failed") == []
    assert events(cloned_database, "auth.reauthenticated") == []
