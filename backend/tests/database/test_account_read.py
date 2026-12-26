"""Reading the account and its sign-in methods on a real database (C02, ADR-0070).

Each test works on its own copy of the migrated database and drives the application's routes with
a test client that runs the application's start-up. What is written is written as the owner role.
"""

import uuid
from collections.abc import Iterator

import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordHashParameters, hash_password
from pydantic import SecretStr
from test_account_deletion import add_personal_organization, team_organization

from app.core.config import Environment, Settings
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
ACCOUNT = "/api/account"
METHODS = "/api/account/sign-in-methods"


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
    database: ClonedDatabase, address: str, *, name: str | None = None, password: bool = True
) -> str:
    account_id = str(uuid.uuid4())  # noqa: TID251 - a test's own identifier
    method_id = str(uuid.uuid4())  # noqa: TID251
    owner_query(
        database,
        f"INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{address}', now())",
    )
    quoted_name = "NULL" if name is None else f"'{name}'"
    owner_query(
        database,
        f"INSERT INTO profiles (account_id, display_name) VALUES"  # noqa: S608
        f" ('{account_id}', {quoted_name})",
    )
    if password:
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


def add_provider(database: ClonedDatabase, account_id: str) -> None:
    owner_query(
        database,
        f"INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" (gen_random_uuid(), '{account_id}', 'https://idp.example.org', 'subject-secret-{account_id}')",
    )


def sign_in(api: TestClient, address: str) -> None:
    response = api.post("/api/auth/sign-in", json={"email": address, "password": PASSPHRASE})
    assert response.status_code == 200


@pytest.mark.req("CASE-AUTH-016")
def test_the_account_is_read_with_its_name_and_no_secret(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address, name="Ada")
    organization_id = add_personal_organization(cloned_database, account_id)
    sign_in(api, address)

    response = api.get(ACCOUNT)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "id": account_id,
        "email": address,
        "email_verified": True,
        "display_name": "Ada",
        "default_organization_id": organization_id,
    }


@pytest.mark.req("CASE-AUTH-016")
def test_an_account_with_no_name_reads_null(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    add_personal_organization(cloned_database, create_account(cloned_database, address))
    sign_in(api, address)

    assert api.get(ACCOUNT).json()["display_name"] is None


@pytest.mark.req("CASE-AUTH-016")
def test_the_default_organization_is_the_account_s_own_personal_one(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    team_organization(cloned_database, [(account_id, "owner")])
    personal = add_personal_organization(cloned_database, account_id)
    other = create_account(cloned_database, new_address())
    add_personal_organization(cloned_database, other)
    sign_in(api, address)

    assert api.get(ACCOUNT).json()["default_organization_id"] == personal


@pytest.mark.req("CASE-AUTH-016")
def test_an_account_whose_organizations_are_already_deleted_is_refused_as_signed_out(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    sign_in(api, address)

    refused = api.get(ACCOUNT)

    assert refused.status_code == 401
    assert refused.json()["code"] == "unauthenticated"
    assert refused.headers["cache-control"] == "no-store"


@pytest.mark.req("CASE-AUTH-016")
def test_the_sign_in_methods_list_the_password_and_the_providers_without_secrets(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    add_provider(cloned_database, account_id)
    other = create_account(cloned_database, new_address())
    add_provider(cloned_database, other)
    sign_in(api, address)

    response = api.get(METHODS)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    methods = response.json()["methods"]
    assert [(m["kind"], m["issuer"]) for m in methods] == [
        ("provider", "https://idp.example.org"),
        ("password", None),
    ]
    assert "subject-secret" not in response.text  # the subject is never shown
    assert "argon2" not in response.text
    assert set(methods[0]) == {"id", "kind", "issuer"}


@pytest.mark.req("CASE-AUTH-016")
def test_a_method_without_a_stored_password_is_not_listed_as_a_password(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    add_provider(cloned_database, account_id)
    sign_in(api, address)
    owner_query(cloned_database, "DELETE FROM credentials")

    methods = api.get(METHODS).json()["methods"]

    assert [m["kind"] for m in methods] == ["provider"]


@pytest.mark.req("CASE-AUTH-016")
def test_a_request_with_no_usable_session_is_refused(api: TestClient) -> None:
    for path in (ACCOUNT, METHODS):
        for headers in ({}, {"Cookie": "session=not-a-token"}):
            refused = api.get(path, headers=headers)
            assert refused.status_code == 401
            assert refused.json()["code"] == "unauthenticated"
            assert refused.headers["cache-control"] == "no-store"
