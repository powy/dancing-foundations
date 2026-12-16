"""Password reset on a real database: a link by email, then a new password and no session left.

Each test works on its own copy of the migrated database and drives the application's routes with
a test client that runs the application's start-up. What is read back is read as the owner role.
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
from foundation_auth.passwords import PasswordHashParameters, hash_password
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PUBLIC_URL = "https://app.example.org"
PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
NEW_PASSPHRASE = "another long passphrase for the tests"  # noqa: S105 - a made-up test value
TOO_SHORT = "short"
RESET = "/api/auth/password-reset"
COMPLETE = "/api/auth/password-reset/complete"
SIGN_IN = "/api/auth/sign-in"
LINK = re.compile(r"https://app\.example\.org/reset-password#token=([A-Za-z0-9_-]{43})")
# Cheap parameters, so the tests need not wait for a full-cost hash.
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)


def new_address() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        public_url=PUBLIC_URL,
        enabled_locales=("en", "fr"),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
    )
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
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


def count(database: ClonedDatabase, table: str, where: str = "true") -> int:
    ((total,),) = owner_query(database, f"SELECT count(*) FROM {table} WHERE {where}")  # noqa: S608
    return int(str(total))


def queued_emails(database: ClonedDatabase, recipient: str) -> list[tuple[str, str]]:
    rows = owner_query(
        database,
        f"SELECT subject, text_body FROM email_outbox WHERE recipient = '{recipient}'"  # noqa: S608
        " ORDER BY created_at",
    )
    return [(str(subject), str(body)) for subject, body in rows]


def link_token(database: ClonedDatabase, recipient: str, position: int = 0) -> str:
    found = LINK.search(queued_emails(database, recipient)[position][1])
    assert found is not None
    return found.group(1)


def sign_in(api: TestClient, address: str, password: str) -> httpx.Response:
    response: httpx.Response = api.post(SIGN_IN, json={"email": address, "password": password})
    return response


def complete(api: TestClient, token: str, **changes: str) -> httpx.Response:
    body = {"token": token, "password": NEW_PASSPHRASE, **changes}
    response: httpx.Response = api.post(COMPLETE, json=body)
    return response


@pytest.mark.req("CASE-AUTH-010")
def test_a_request_for_an_account_with_a_password_writes_one_short_link_and_one_email(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)

    response = api.post(RESET, json={"email": f"  {address.upper()} "})

    assert response.status_code == 202
    assert response.content == b""
    ((purpose, owner, email, language, lifetime),) = owner_query(
        cloned_database,
        "SELECT purpose, account_id::text, email, language,"
        " extract(epoch FROM expires_at - created_at) FROM auth_tokens",
    )
    assert (purpose, owner, email, language) == ("password_reset", account_id, address, None)
    assert lifetime == 1800
    ((subject, _),) = queued_emails(cloned_database, address)
    assert subject == "Reset your password for Application"
    assert len(link_token(cloned_database, address)) == 43


@pytest.mark.req("CASE-AUTH-010")
def test_an_unknown_address_and_an_account_that_may_not_sign_in_get_the_same_answer_and_no_email(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    known = new_address()
    blocked = new_address()
    create_account(cloned_database, known)
    create_account(cloned_database, blocked, status="blocked")

    answers = [
        api.post(RESET, json={"email": address}) for address in (known, blocked, new_address())
    ]

    assert {(a.status_code, a.content, a.headers["cache-control"]) for a in answers} == {
        (202, b"", "no-store")
    }
    assert count(cloned_database, "auth_tokens") == 1
    assert count(cloned_database, "email_outbox") == 1
    assert queued_emails(cloned_database, blocked) == []


@pytest.mark.req("CASE-AUTH-010")
def test_a_request_refused_for_its_address_or_language_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    bad_address = api.post(RESET, json={"email": "no-at-sign"})
    bad_language = api.post(RESET, json={"email": address, "language": "de"})

    assert (bad_address.status_code, bad_language.status_code) == (422, 422)
    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0


@pytest.mark.req("CASE-AUTH-011")
def test_completing_replaces_the_password_ends_every_session_and_tells_the_person(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    other_address = new_address()
    other = create_account(cloned_database, other_address)
    assert sign_in(api, address, PASSPHRASE).status_code == 200
    owner_query(
        cloned_database,
        "INSERT INTO sessions (id, account_id, token_hash, transport, aal, created_at,"  # noqa: S608
        " last_seen_at, reauthenticated_at, expires_at) VALUES"
        f" (gen_random_uuid(), '{other}', sha256('other'::bytea), 'cookie', 1, now(), now(),"
        " now(), now() + interval '1 day')",
    )
    api.post(RESET, json={"email": address})
    api.post(RESET, json={"email": address})

    response = complete(api, link_token(cloned_database, address), language="fr")

    assert (response.status_code, response.content) == (204, b"")
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    assert sign_in(api, address, PASSPHRASE).status_code == 401
    assert sign_in(api, address, NEW_PASSPHRASE).status_code == 200
    # Every session of the account ended, then the new sign-in made one; the other account's stays.
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 1
    assert count(cloned_database, "sessions", f"account_id = '{other}'") == 1
    # The link, and the other link the account had, are consumed.
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 0
    assert complete(api, link_token(cloned_database, address, 1)).status_code == 400
    ((action, actor, details),) = owner_query(
        cloned_database,
        "SELECT action, actor_id::text, details::text FROM auth_events"
        " WHERE action = 'auth.password_reset_completed'",
    )
    assert (action, actor, details) == ("auth.password_reset_completed", account_id, "{}")
    subjects = [subject for subject, _ in queued_emails(cloned_database, address)]
    assert subjects[-1] == "Votre mot de passe pour Application a changé"


@pytest.mark.req("CASE-AUTH-011")
def test_a_link_that_is_unknown_used_or_expired_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    api.post(RESET, json={"email": address})
    api.post(RESET, json={"email": address})
    expired = link_token(cloned_database, address, 1)
    token_hash = f"sha256(decode(translate('{expired}', '-_', '+/') || '=', 'base64'))"
    expire = (
        "UPDATE auth_tokens SET expires_at = now() - interval '1 second',"  # noqa: S608
        f" created_at = now() - interval '1 hour' WHERE token_hash = {token_hash}"
    )
    owner_query(cloned_database, expire)
    used = link_token(cloned_database, address, 0)
    assert complete(api, used).status_code == 204
    before = count(cloned_database, "auth_events")

    answers = [complete(api, token) for token in (used, expired, "A" * 43, "not a token")]

    assert {answer.status_code for answer in answers} == {400}
    assert {answer.json()["code"] for answer in answers} == {"invalid_link"}
    assert count(cloned_database, "auth_events") == before
    assert count(cloned_database, "email_outbox", f"recipient = '{address}'") == 3


@pytest.mark.req("CASE-AUTH-011")
def test_a_refused_password_leaves_the_link_usable_and_the_password_unchanged(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    api.post(RESET, json={"email": address})
    token = link_token(cloned_database, address)

    refused = complete(api, token, **{"password": TOO_SHORT})

    assert refused.status_code == 422
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 1
    assert sign_in(api, address, PASSPHRASE).status_code == 200
    assert complete(api, token).status_code == 204


@pytest.mark.req("CASE-AUTH-011")
def test_a_link_of_an_account_that_was_blocked_since_is_not_usable(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    api.post(RESET, json={"email": address})
    owner_query(
        cloned_database,
        f"UPDATE accounts SET status = 'blocked' WHERE id = '{account_id}'",  # noqa: S608
    )

    assert complete(api, link_token(cloned_database, address)).status_code == 400
