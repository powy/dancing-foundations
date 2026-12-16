"""Creating an organization and its general page on a real database (C11, ADR-0044, ADR-0067).

Each test works on its own copy of the migrated database and drives the application's routes with
a test client that runs the application's start-up. What is read back is read as the owner role.
"""

import asyncio
import uuid
from collections.abc import Iterator

import httpx
import pytest
import sqlalchemy as sa
from csrf_proof import CSRF_PROOF
from database_access import business_session, engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordHashParameters, hash_password
from pydantic import SecretStr
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.unit_of_work import unit_of_work
from app.main import create_app
from app.platform.organizations.context import OrganizationContext
from app.platform.organizations.permissions import Role
from app.platform.organizations.service import (
    OrganizationRenamed,
    OrganizationVersionChanged,
    create_organization,
    lock_role,
    rename_organization,
)

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
SIGN_IN = "/api/auth/sign-in"
ORGANIZATIONS = "/api/orgs"
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)


def new_id() -> str:
    return str(uuid.uuid4())  # noqa: TID251 - a test's own identifier


def create_account(database: ClonedDatabase) -> tuple[str, str]:
    """An active account that signs in with the passphrase: its identifier and address."""
    account_id, method_id, address = new_id(), new_id(), f"person-{new_id()}@example.org"
    owner_query(
        database,
        "INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{address}', now())",
    )
    owner_query(
        database,
        "INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" ('{method_id}', '{account_id}', 'local', '{account_id}')",
    )
    owner_query(
        database,
        "INSERT INTO credentials (sign_in_method_id, password_hash) VALUES"  # noqa: S608
        f" ('{method_id}', '{hash_password(CHEAP, PASSPHRASE)}')",
    )
    return account_id, address


def add_membership(
    database: ClonedDatabase, organization_id: str, account_id: str, role: str
) -> None:
    owner_query(
        database,
        "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"  # noqa: S608
        f" ('{new_id()}', '{organization_id}', '{account_id}', '{role}')",
    )


def add_personal_organization(database: ClonedDatabase, account_id: str) -> str:
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, is_personal, personal_account_id) VALUES"  # noqa: S608
        f" ('{organization_id}', true, '{account_id}')",
    )
    add_membership(database, organization_id, account_id, "owner")
    return organization_id


def build_api(cloned_database: ClonedDatabase) -> TestClient:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
    )
    return TestClient(create_app(settings), headers=CSRF_PROOF)


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with build_api(cloned_database) as client:
        yield client


def sign_in(api: TestClient, address: str) -> None:
    assert api.post(SIGN_IN, json={"email": address, "password": PASSPHRASE}).status_code == 200


def signed_in(api: TestClient, database: ClonedDatabase) -> str:
    account_id, address = create_account(database)
    sign_in(api, address)
    return account_id


def organizations_of(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database, "SELECT id, is_personal, name, version FROM organizations ORDER BY created_at"
    )


def rename(
    api: TestClient, organization_id: str, body: dict[str, object], if_match: str | None
) -> httpx.Response:
    headers = {} if if_match is None else {"If-Match": if_match}
    response: httpx.Response = api.patch(
        f"{ORGANIZATIONS}/{organization_id}", json=body, headers=headers
    )
    return response


def create(api: TestClient, name: str = "Acme") -> dict[str, object]:
    response = api.post(ORGANIZATIONS, json={"name": name})
    assert response.status_code == 201
    body: dict[str, object] = response.json()
    return body


@pytest.mark.req("CONF-ORG-002")
def test_an_account_creates_an_organization_and_becomes_its_owner(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)

    response = api.post(ORGANIZATIONS, json={"name": "  Acme  "})

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Acme"
    assert (body["is_personal"], body["role"], body["version"]) == (False, "owner", 1)
    assert response.headers["location"] == f"{ORGANIZATIONS}/{body['id']}"
    assert response.headers["etag"] == '"1"'
    assert response.headers["cache-control"] == "no-store"
    assert owner_query(
        cloned_database,
        f"SELECT is_personal, name, version FROM organizations WHERE id = '{body['id']}'",  # noqa: S608
    ) == [(False, "Acme", 1)]
    assert owner_query(
        cloned_database,
        "SELECT account_id::text, role FROM memberships"  # noqa: S608
        f" WHERE organization_id = '{body['id']}'",
    ) == [(account_id, "owner")]


@pytest.mark.req("CONF-ORG-002")
@pytest.mark.parametrize(
    "body",
    [{}, {"name": ""}, {"name": "   "}, {"name": "x" * 101}, {"name": 3}, {"name": "A", "x": 1}],
)
def test_a_name_that_is_not_a_name_is_refused_and_nothing_is_written(
    api: TestClient, cloned_database: ClonedDatabase, body: dict[str, object]
) -> None:
    signed_in(api, cloned_database)

    response = api.post(ORGANIZATIONS, json=body)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_failed"
    assert organizations_of(cloned_database) == []


@pytest.mark.req("CONF-ORG-002")
def test_a_name_of_the_longest_length_is_accepted(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)

    assert api.post(ORGANIZATIONS, json={"name": "x" * 100}).status_code == 201


@pytest.mark.req("CONF-ORG-002")
def test_creating_without_a_session_is_a_401_and_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    response = api.post(ORGANIZATIONS, json={"name": "Acme"})

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    assert organizations_of(cloned_database) == []


@pytest.mark.req("CASE-ORG-007")
def test_a_creation_whose_membership_cannot_be_written_leaves_no_organization(
    cloned_database: ClonedDatabase,
) -> None:
    unknown_account = uuid.uuid4()  # noqa: TID251 - an account that does not exist

    async def create_for_nobody() -> None:
        engine = engine_for(cloned_database)
        try:
            async with unit_of_work(engine) as session:
                await create_organization(session, unknown_account, "Acme", utc_now())
        finally:
            await engine.dispose()

    with pytest.raises(IntegrityError):
        asyncio.run(create_for_nobody())

    assert organizations_of(cloned_database) == []
    assert owner_query(cloned_database, "SELECT count(*) FROM memberships") == [(0,)]


@pytest.mark.req("CONF-ORG-003")
def test_a_member_reads_the_organization_with_its_role_and_version(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    created = create(api)

    response = api.get(f"{ORGANIZATIONS}/{created['id']}")

    assert response.status_code == 200
    assert response.json() == created
    assert response.headers["etag"] == '"1"'
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.req("CONF-ORG-003")
def test_another_account_cannot_read_or_rename_it(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id = signed_in(api, cloned_database)
    created = create(api)
    stranger_id, stranger_address = create_account(cloned_database)
    assert owner_id != stranger_id
    api.cookies.clear()
    sign_in(api, stranger_address)

    read = api.get(f"{ORGANIZATIONS}/{created['id']}")
    renamed = rename(api, str(created["id"]), {"name": "Taken"}, '"1"')
    unknown = api.get(f"{ORGANIZATIONS}/{new_id()}")

    assert read.status_code == renamed.status_code == unknown.status_code == 404
    assert read.json()["code"] == "not_found"
    assert {**read.json(), "request_id": None} == {**unknown.json(), "request_id": None}
    assert owner_query(cloned_database, "SELECT name, version FROM organizations") == [("Acme", 1)]


@pytest.mark.req("CONF-ORG-004")
def test_a_rename_with_the_version_read_gives_the_next_version(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    created = create(api)

    response = rename(api, str(created["id"]), {"name": " Acme Corp "}, '"1"')

    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["version"], body["role"]) == ("Acme Corp", 2, "owner")
    assert response.headers["etag"] == '"2"'
    assert api.get(f"{ORGANIZATIONS}/{created['id']}").json() == body
    assert owner_query(cloned_database, "SELECT name, version FROM organizations") == [
        ("Acme Corp", 2)
    ]


@pytest.mark.req("CONF-ORG-004")
def test_the_second_of_two_renames_from_one_version_is_refused_and_loses_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    created = create(api)
    organization_id = str(created["id"])

    without = rename(api, organization_id, {"name": "One"}, None)
    first = rename(api, organization_id, {"name": "Two"}, '"1"')
    second = rename(api, organization_id, {"name": "Three"}, '"1"')
    star = rename(api, organization_id, {"name": "Four"}, "*")

    assert (without.status_code, without.json()["code"]) == (428, "precondition_required")
    assert first.status_code == 200
    assert (second.status_code, second.json()["code"]) == (412, "precondition_failed")
    assert star.status_code == 412
    assert owner_query(cloned_database, "SELECT name, version FROM organizations") == [("Two", 2)]


@pytest.mark.req("CONF-ORG-004")
def test_the_write_itself_refuses_a_version_that_is_no_longer_current(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    organization_id = uuid.UUID(str(create(api)["id"]))
    assert rename(api, str(organization_id), {"name": "Two"}, '"1"').status_code == 200

    async def write_from(version: int) -> object:
        async with business_session(cloned_database) as session:
            outcome = await rename_organization(
                session, organization_id, "Late", version, utc_now()
            )
            await session.commit()
            return outcome

    assert isinstance(asyncio.run(write_from(1)), OrganizationVersionChanged)
    assert owner_query(cloned_database, "SELECT name, version FROM organizations") == [("Two", 2)]
    assert isinstance(asyncio.run(write_from(2)), OrganizationRenamed)


@pytest.mark.req("CONF-ORG-004")
def test_a_weak_tag_is_accepted_an_empty_change_writes_nothing_and_a_null_name_is_refused(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    organization_id = str(create(api)["id"])

    empty = rename(api, organization_id, {}, '"1"')
    cleared = rename(api, organization_id, {"name": None}, '"1"')
    blank = rename(api, organization_id, {"name": "  "}, '"1"')
    unknown_field = rename(api, organization_id, {"version": 9}, '"1"')
    weak = rename(api, organization_id, {"name": "Weak"}, 'W/"1"')

    assert empty.status_code == 200
    assert empty.json()["version"] == 1
    assert {cleared.status_code, blank.status_code, unknown_field.status_code} == {422}
    assert cleared.json()["code"] == "validation_failed"
    assert weak.status_code == 200
    assert owner_query(cloned_database, "SELECT name, version FROM organizations") == [("Weak", 2)]


@pytest.mark.req("CASE-ORG-008")
@pytest.mark.parametrize(("role", "status"), [("owner", 200), ("admin", 200), ("member", 403)])
def test_the_right_to_rename_follows_the_role(
    api: TestClient, cloned_database: ClonedDatabase, role: str, status: int
) -> None:
    owner_id, _ = create_account(cloned_database)
    organization_id = new_id()
    owner_query(
        cloned_database,
        "INSERT INTO organizations (id, is_personal, name) VALUES"  # noqa: S608
        f" ('{organization_id}', false, 'Acme')",
    )
    add_membership(cloned_database, organization_id, owner_id, "owner")
    account_id, address = create_account(cloned_database)
    add_membership(cloned_database, organization_id, account_id, role)
    sign_in(api, address)

    read = api.get(f"{ORGANIZATIONS}/{organization_id}")
    response = rename(api, organization_id, {"name": "Renamed"}, '"1"')

    assert read.status_code == 200
    assert read.json()["role"] == role
    assert response.status_code == status
    expected = ("Renamed", 2) if status == 200 else ("Acme", 1)
    assert owner_query(
        cloned_database,
        f"SELECT name, version FROM organizations WHERE id = '{organization_id}'",  # noqa: S608
    ) == [expected]
    if status == 403:
        assert response.json()["code"] == "forbidden"
        assert response.headers["cache-control"] == "no-store"


@pytest.mark.req("CASE-ORG-008")
def test_the_role_is_read_again_under_a_shared_lock_in_the_unit_of_work(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id, _ = create_account(cloned_database)
    organization_id = new_id()
    owner_query(
        cloned_database,
        "INSERT INTO organizations (id, is_personal, name) VALUES"  # noqa: S608
        f" ('{organization_id}', false, 'Acme')",
    )
    add_membership(cloned_database, organization_id, owner_id, "admin")

    async def role_found(account: str) -> Role | None:
        async with business_session(cloned_database) as session:
            context = OrganizationContext(
                uuid.UUID(organization_id), uuid.UUID(account), Role.OWNER
            )
            async with session.begin():
                return await lock_role(session, context)

    # The role held now, not the one the context started with; nothing for an account that left.
    assert asyncio.run(role_found(owner_id)) is Role.ADMIN
    assert asyncio.run(role_found(new_id())) is None


@pytest.mark.req("CASE-ORG-009")
def test_the_personal_organization_has_no_name_to_change(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    personal_id = add_personal_organization(cloned_database, account_id)
    sign_in(api, address)

    read = api.get(f"{ORGANIZATIONS}/{personal_id}")
    response = rename(api, personal_id, {"name": "Mine"}, '"1"')

    assert read.status_code == 200
    body = read.json()
    assert (body["name"], body["is_personal"], body["role"]) == (None, True, "owner")
    assert (response.status_code, response.json()["code"]) == (409, "conflict")
    assert owner_query(cloned_database, "SELECT name, version FROM organizations") == [(None, 1)]


@pytest.mark.req("CASE-ORG-010")
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE organizations SET is_personal = true",
        "UPDATE organizations SET personal_account_id = NULL",
        "UPDATE organizations SET id = gen_random_uuid()",
        "UPDATE organizations SET created_at = now()",
        "UPDATE memberships SET account_id = gen_random_uuid()",
        "UPDATE memberships SET organization_id = gen_random_uuid()",
        "DELETE FROM organizations",
        "DELETE FROM memberships",
    ],
)
def test_the_application_role_changes_only_what_a_rename_and_a_role_change_need(
    api: TestClient, cloned_database: ClonedDatabase, statement: str
) -> None:
    signed_in(api, cloned_database)
    create(api)

    async def run(sql: str) -> None:
        async with business_session(cloned_database) as session:
            await session.execute(sa.text(sql))

    with pytest.raises(DBAPIError, match="permission denied"):
        asyncio.run(run(statement))


@pytest.mark.req("CASE-ORG-010")
def test_the_application_role_may_change_the_name_the_version_and_a_role(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    create(api)

    async def run() -> None:
        async with business_session(cloned_database) as session:
            await session.execute(
                sa.text("UPDATE organizations SET name = 'N', version = 3, updated_at = now()")
            )
            await session.execute(sa.text("UPDATE memberships SET role = 'admin'"))
            await session.commit()

    asyncio.run(run())

    assert owner_query(cloned_database, "SELECT name, version FROM organizations") == [("N", 3)]
