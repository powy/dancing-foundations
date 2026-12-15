"""Email change on a real database: a link to the new address, and the address changes only there.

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
CHANGE = "/api/auth/email-change"
COMPLETE = "/api/auth/email-change/complete"
SIGN_IN = "/api/auth/sign-in"
LINK = re.compile(r"https://app\.example\.org/confirm-email#token=([A-Za-z0-9_-]{43})")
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


def email_of(database: ClonedDatabase, account_id: str) -> str:
    ((address,),) = owner_query(
        database,
        f"SELECT email FROM accounts WHERE id = '{account_id}'",  # noqa: S608
    )
    return str(address)


def signed_in(api: TestClient, address: str) -> None:
    response = api.post(SIGN_IN, json={"email": address, "password": PASSPHRASE})
    assert response.status_code == 200


def age_the_proof(database: ClonedDatabase, account_id: str) -> None:
    owner_query(
        database,
        "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )


def ask(api: TestClient, address: str, **changes: str) -> httpx.Response:
    response: httpx.Response = api.post(CHANGE, json={"email": address, **changes})
    return response


def events(database: ClonedDatabase, action: str) -> list[tuple[str, str]]:
    rows = owner_query(
        database,
        f"SELECT actor_id::text, details::text FROM auth_events WHERE action = '{action}'",  # noqa: S608
    )
    return [(str(actor), str(details)) for actor, details in rows]


@pytest.mark.req("CASE-AUTH-013")
def test_a_request_stores_one_link_and_queues_the_link_and_the_notice(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    wanted = new_address()
    signed_in(api, address)

    response = ask(api, f"  {wanted.upper()} ", language="fr")

    assert (response.status_code, response.content) == (202, b"")
    assert response.headers["cache-control"] == "no-store"
    ((purpose, owner, email, language, lifetime),) = owner_query(
        cloned_database,
        "SELECT purpose, account_id::text, email, language,"
        " extract(epoch FROM expires_at - created_at) FROM auth_tokens",
    )
    assert (purpose, owner, email, language) == ("email_change", account_id, wanted, None)
    assert lifetime == 1800
    ((subject, body),) = queued_emails(cloned_database, wanted)
    assert subject == "Confirmez votre nouvelle adresse e-mail pour Application"
    assert len(link_token(cloned_database, wanted)) == 43
    assert "Quelqu'un a demandé" in body
    ((notice, _),) = queued_emails(cloned_database, address)
    assert notice.startswith("Un changement d'adresse e-mail a été demandé")
    # The address is still the old one: the change waits for the link.
    assert email_of(cloned_database, account_id) == address
    assert events(cloned_database, "auth.email_change_requested") == [(account_id, "{}")]


@pytest.mark.req("CASE-AUTH-013")
def test_a_request_without_a_recent_proof_is_refused_and_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    signed_in(api, address)
    age_the_proof(cloned_database, account_id)

    refused = ask(api, new_address())

    assert refused.status_code == 403
    assert refused.json()["code"] == "reauthentication_required"
    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0


@pytest.mark.req("CASE-AUTH-013")
def test_a_request_with_no_session_is_refused(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    response = ask(api, new_address())

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    assert count(cloned_database, "auth_tokens") == 0


@pytest.mark.req("CASE-AUTH-013")
def test_the_own_address_and_an_address_another_account_has_get_the_same_answer_and_nothing_else(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    taken = new_address()
    create_account(cloned_database, address)
    create_account(cloned_database, taken)
    signed_in(api, address)

    answers = [ask(api, own) for own in (address, taken, new_address())]

    assert {(a.status_code, a.content, a.headers["cache-control"]) for a in answers} == {
        (202, b"", "no-store")
    }
    # Only the free address stored a link and queued its two emails.
    assert count(cloned_database, "auth_tokens") == 1
    assert count(cloned_database, "email_outbox") == 2
    assert queued_emails(cloned_database, taken) == []
    assert len(events(cloned_database, "auth.email_change_requested")) == 1


@pytest.mark.req("CASE-AUTH-013")
def test_a_request_refused_for_its_address_or_language_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    signed_in(api, address)

    bad_address = ask(api, "no-at-sign")
    bad_language = ask(api, new_address(), language="de")

    assert (bad_address.status_code, bad_language.status_code) == (422, 422)
    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0


@pytest.mark.req("CASE-AUTH-013")
def test_a_new_request_consumes_the_earlier_link(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    first, second = new_address(), new_address()
    signed_in(api, address)
    ask(api, first)
    ask(api, second)

    assert api.post(COMPLETE, json={"token": link_token(cloned_database, first)}).status_code == 400
    assert (
        api.post(COMPLETE, json={"token": link_token(cloned_database, second)}).status_code == 204
    )


@pytest.mark.req("CASE-AUTH-014")
def test_confirming_replaces_the_address_tells_the_former_one_and_keeps_the_sessions(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    wanted = new_address()
    signed_in(api, address)
    ask(api, wanted)

    response = api.post(
        COMPLETE, json={"token": link_token(cloned_database, wanted), "language": "fr"}
    )

    assert (response.status_code, response.content) == (204, b"")
    assert response.headers["cache-control"] == "no-store"
    assert email_of(cloned_database, account_id) == wanted
    # The notice to the former address is the second email it received, in French.
    notice_subject, _ = queued_emails(cloned_database, address)[1]
    assert notice_subject == "L'adresse e-mail de votre compte Application a changé"
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 0
    assert events(cloned_database, "auth.email_changed") == [(account_id, "{}")]
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 1
    # The account signs in with the new address, no longer with the old one.
    new_session = api.post(SIGN_IN, json={"email": wanted, "password": PASSPHRASE})
    old_session = api.post(SIGN_IN, json={"email": address, "password": PASSPHRASE})
    assert (new_session.status_code, old_session.status_code) == (200, 401)


@pytest.mark.req("CASE-AUTH-014")
def test_confirming_needs_no_session_but_a_link_that_is_usable_once(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    wanted = new_address()
    signed_in(api, address)
    ask(api, wanted)
    token = link_token(cloned_database, wanted)
    api.cookies.clear()

    first = api.post(COMPLETE, json={"token": token})
    again = api.post(COMPLETE, json={"token": token})

    assert (first.status_code, again.status_code) == (204, 400)
    assert again.json()["code"] == "invalid_link"
    assert email_of(cloned_database, account_id) == wanted
    assert len(queued_emails(cloned_database, address)) == 2


@pytest.mark.req("CASE-AUTH-014")
def test_an_expired_link_and_a_blocked_account_change_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    wanted = new_address()
    signed_in(api, address)
    ask(api, wanted)
    token = link_token(cloned_database, wanted)
    owner_query(cloned_database, "UPDATE auth_tokens SET expires_at = now() - interval '1 second'")
    expired = api.post(COMPLETE, json={"token": token})
    owner_query(cloned_database, "UPDATE auth_tokens SET expires_at = now() + interval '1 hour'")
    owner_query(
        cloned_database,
        f"UPDATE accounts SET status = 'blocked' WHERE id = '{account_id}'",  # noqa: S608
    )
    blocked = api.post(COMPLETE, json={"token": token})

    assert (expired.status_code, blocked.status_code) == (400, 400)
    assert email_of(cloned_database, account_id) == address
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 1
    assert events(cloned_database, "auth.email_changed") == []


@pytest.mark.req("CASE-AUTH-014")
def test_an_address_taken_since_the_request_is_a_conflict_and_changes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    wanted = new_address()
    signed_in(api, address)
    ask(api, wanted)
    token = link_token(cloned_database, wanted)
    create_account(cloned_database, wanted)

    response = api.post(COMPLETE, json={"token": token})

    assert response.status_code == 409
    assert response.json()["code"] == "conflict"
    assert email_of(cloned_database, account_id) == address
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 1
    assert len(queued_emails(cloned_database, address)) == 1


@pytest.mark.req("CASE-AUTH-014")
def test_a_token_that_is_not_one_is_refused(api: TestClient) -> None:
    answers = [api.post(COMPLETE, json={"token": token}) for token in ("short", "A" * 43, "é" * 43)]

    assert {(a.status_code, a.json()["code"]) for a in answers} == {(400, "invalid_link")}
