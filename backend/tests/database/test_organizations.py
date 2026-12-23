"""Creating an organization and its general page on a real database (C11, ADR-0044, ADR-0067).

Each test works on its own copy of the migrated database and drives the application's routes with
a test client that runs the application's start-up. What is read back is read as the owner role.
"""

import asyncio
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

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
    lock_organization,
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
    assert response.headers["cache-control"] == "private, no-store"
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
    assert response.headers["cache-control"] == "private, no-store"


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
        assert response.headers["cache-control"] == "private, no-store"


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


def team_organization(database: ClonedDatabase, members: list[tuple[str, str]]) -> str:
    """A team organization holding these (account, role) memberships; its identifier."""
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, is_personal, name) VALUES"  # noqa: S608
        f" ('{organization_id}', false, 'Acme')",
    )
    for account_id, role in members:
        add_membership(database, organization_id, account_id, role)
    return organization_id


def change_role(
    api: TestClient, organization_id: str, account_id: str, role: str
) -> httpx.Response:
    response: httpx.Response = api.patch(
        f"{ORGANIZATIONS}/{organization_id}/members/{account_id}", json={"role": role}
    )
    return response


def roles_of(database: ClonedDatabase, organization_id: str) -> dict[str, str]:
    rows = owner_query(
        database,
        f"SELECT account_id, role FROM memberships WHERE organization_id = '{organization_id}'",  # noqa: S608
    )
    return {str(account): str(role) for account, role in rows}


@pytest.mark.req("CASE-ORG-011")
def test_an_owner_makes_a_second_owner_and_the_answer_names_the_role(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    other_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (other_id, "member")]
    )
    sign_in(api, address)

    response = change_role(api, organization_id, other_id, "owner")

    assert response.status_code == 200
    assert response.json() == {"account_id": other_id, "role": "owner"}
    assert response.headers["cache-control"] == "private, no-store"
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner", other_id: "owner"}


@pytest.mark.req("CASE-ORG-011")
@pytest.mark.parametrize(
    "case",
    [
        ("admin", "member", "admin", 200),
        ("admin", "admin", "member", 200),
        ("admin", "member", "owner", 403),
        ("admin", "owner", "member", 403),
        ("member", "member", "admin", 403),
    ],
)
def test_the_right_to_change_a_role_follows_the_roles_involved(
    api: TestClient, cloned_database: ClonedDatabase, case: tuple[str, str, str, int]
) -> None:
    caller, target, new_role, status = case
    owner_id, _ = create_account(cloned_database)
    caller_id, address = create_account(cloned_database)
    target_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (caller_id, caller), (target_id, target)]
    )
    sign_in(api, address)

    response = change_role(api, organization_id, target_id, new_role)

    assert response.status_code == status
    expected = new_role if status == 200 else target
    # An owner that was not touched stays, whatever the answer.
    assert roles_of(cloned_database, organization_id)[target_id] == expected
    if status == 403:
        assert response.json()["code"] == "forbidden"


@pytest.mark.req("CASE-ORG-011")
def test_a_member_of_no_place_and_an_unknown_role_or_account_are_refused(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    stranger_id, _ = create_account(cloned_database)
    other_organization = team_organization(cloned_database, [(stranger_id, "member")])
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, address)

    unknown_account = change_role(api, organization_id, new_id(), "admin")
    # A member of another organization is no member of this one.
    foreign_account = change_role(api, organization_id, stranger_id, "admin")
    not_a_member = change_role(api, other_organization, stranger_id, "owner")
    bad_role = change_role(api, organization_id, owner_id, "boss")
    extra = api.patch(
        f"{ORGANIZATIONS}/{organization_id}/members/{owner_id}",
        json={"role": "owner", "account_id": owner_id},
    )

    assert [r.status_code for r in (unknown_account, foreign_account, not_a_member)] == [404] * 3
    assert (bad_role.status_code, extra.status_code) == (422, 422)
    assert roles_of(cloned_database, other_organization) == {stranger_id: "member"}


@pytest.mark.req("CASE-ORG-012")
def test_the_last_owner_cannot_lose_the_role_even_by_their_own_hand(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    member_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (member_id, "member")]
    )
    sign_in(api, address)

    refused = [change_role(api, organization_id, owner_id, role) for role in ("admin", "member")]
    same = change_role(api, organization_id, owner_id, "owner")

    assert [(r.status_code, r.json()["code"]) for r in refused] == [(409, "conflict")] * 2
    assert same.status_code == 200
    assert roles_of(cloned_database, organization_id)[owner_id] == "owner"


@pytest.mark.req("CASE-ORG-012")
def test_an_owner_who_is_not_the_last_may_hand_the_role_on_then_step_down(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    other_id, _ = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner"), (other_id, "admin")])
    sign_in(api, address)

    promote = change_role(api, organization_id, other_id, "owner")
    step_down = change_role(api, organization_id, owner_id, "member")
    # Now the caller is a member: the right is asked again with the role held now.
    again = change_role(api, organization_id, owner_id, "owner")

    assert (promote.status_code, step_down.status_code) == (200, 200)
    assert again.status_code == 403
    assert roles_of(cloned_database, organization_id) == {other_id: "owner", owner_id: "member"}


@pytest.mark.req("CASE-ORG-012")
def test_an_owner_demotes_another_owner_while_a_third_remains(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    ids = [create_account(cloned_database) for _ in range(2)]
    other_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(ids[0][0], "owner"), (ids[1][0], "owner"), (other_id, "member")]
    )
    sign_in(api, ids[0][1])

    first = change_role(api, organization_id, ids[1][0], "admin")
    last = change_role(api, organization_id, ids[0][0], "admin")

    assert (first.status_code, last.status_code) == (200, 409)
    assert roles_of(cloned_database, organization_id)[ids[0][0]] == "owner"


@pytest.mark.req("CASE-ORG-013")
@pytest.mark.parametrize("attempt", range(3))
@pytest.mark.parametrize("each_other", [True, False], ids=["each-other", "each-themselves"])
def test_two_owners_who_demote_at_once_leave_one_owner(
    cloned_database: ClonedDatabase, attempt: int, each_other: bool
) -> None:
    first_id, first_address = create_account(cloned_database)
    second_id, second_address = create_account(cloned_database)
    third_id, _ = create_account(cloned_database)
    # A third, ordinary member, so that the organization is not simply empty of reasons.
    organization_id = team_organization(
        cloned_database, [(first_id, "owner"), (second_id, "owner"), (third_id, "member")]
    )
    barrier = threading.Barrier(2)

    def cookie_of(client: TestClient, address: str) -> str:
        sign_in(client, address)
        cookie = f"session={client.cookies['session']}"
        client.cookies.clear()
        return cookie

    def demote(client: TestClient, cookie: str, target: str) -> httpx.Response:
        barrier.wait(timeout=30)
        response: httpx.Response = client.patch(
            f"{ORGANIZATIONS}/{organization_id}/members/{target}",
            json={"role": "member"},
            headers={"Cookie": cookie},
        )
        return response

    # One application, two sessions: the requests run at the same time on the same database.
    with build_api(cloned_database) as client, ThreadPoolExecutor(max_workers=2) as pool:
        first_cookie = cookie_of(client, first_address)
        second_cookie = cookie_of(client, second_address)
        results = [
            pool.submit(demote, client, first_cookie, second_id if each_other else first_id),
            pool.submit(demote, client, second_cookie, first_id if each_other else second_id),
        ]
        statuses = sorted(result.result().status_code for result in results)

    # One change wins. The other is refused once it sees the true state: `403` when it was
    # demoted meanwhile and no longer has the right, `409` when it would remove the last owner.
    # Never both pass, and never a failure of the database.
    assert statuses == [200, 403 if each_other else 409]
    assert list(roles_of(cloned_database, organization_id).values()).count("owner") == 1


@pytest.mark.req("CASE-ORG-013")
def test_a_role_change_waits_for_the_organization_lock_and_checks_the_state_it_leaves(
    cloned_database: ClonedDatabase,
) -> None:
    first_id, first_address = create_account(cloned_database)
    second_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(first_id, "owner"), (second_id, "owner")]
    )

    async def scenario(client: TestClient) -> tuple[bool, int]:
        async with business_session(cloned_database) as session, session.begin():
            # Another change holds the organization and takes the second owner's role away.
            await lock_organization(session, uuid.UUID(organization_id))
            await session.execute(
                sa.text("UPDATE memberships SET role = 'member' WHERE account_id = :account"),
                {"account": uuid.UUID(second_id)},
            )
            # The first owner steps down at the same time: with two owners in the table, as far
            # as a request that did not wait could see, it would pass.
            request = asyncio.create_task(
                asyncio.to_thread(change_role, client, organization_id, first_id, "member")
            )
            await asyncio.sleep(1.0)
            waited = not request.done()
        return waited, (await request).status_code

    with build_api(cloned_database) as client:
        sign_in(client, first_address)
        waited, status = asyncio.run(scenario(client))

    assert waited
    assert status == 409
    assert roles_of(cloned_database, organization_id) == {first_id: "owner", second_id: "member"}


def remove(api: TestClient, organization_id: str, account_id: str) -> httpx.Response:
    response: httpx.Response = api.delete(f"{ORGANIZATIONS}/{organization_id}/members/{account_id}")
    return response


def leave(api: TestClient, organization_id: str, name: str | None = None) -> httpx.Response:
    body = None if name is None else {"name": name}
    response: httpx.Response = api.post(f"{ORGANIZATIONS}/{organization_id}/leave", json=body)
    return response


@pytest.mark.req("CASE-ORG-025")
@pytest.mark.parametrize(
    "case",
    [
        ("owner", "owner", 204),
        ("owner", "admin", 204),
        ("owner", "member", 204),
        ("admin", "admin", 204),
        ("admin", "member", 204),
        ("admin", "owner", 403),
        ("member", "member", 403),
        ("member", "admin", 403),
        ("member", "owner", 403),
    ],
)
def test_the_right_to_remove_a_member_follows_the_roles_involved(
    api: TestClient, cloned_database: ClonedDatabase, case: tuple[str, str, int]
) -> None:
    caller, target, status = case
    owner_id, _ = create_account(cloned_database)
    caller_id, address = create_account(cloned_database)
    target_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (caller_id, caller), (target_id, target)]
    )
    sign_in(api, address)

    response = remove(api, organization_id, target_id)

    assert response.status_code == status
    assert (target_id in roles_of(cloned_database, organization_id)) == (status != 204)
    if status == 403:
        assert response.json()["code"] == "forbidden"


@pytest.mark.req("CASE-ORG-025")
@pytest.mark.parametrize("role", ["owner", "admin", "member"])
def test_a_member_of_any_role_leaves_when_another_owner_remains(
    api: TestClient, cloned_database: ClonedDatabase, role: str
) -> None:
    owner_id, _ = create_account(cloned_database)
    leaver_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner"), (leaver_id, role)])
    sign_in(api, address)

    response = leave(api, organization_id)

    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["Cache-Control"] == "private, no-store"
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner"}


@pytest.mark.req("CASE-ORG-025")
def test_removing_oneself_is_leaving_and_follows_the_rule_of_leaving(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, _ = create_account(cloned_database)
    member_id, address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (member_id, "member")]
    )
    sign_in(api, address)

    # A member may not remove another, yet may remove themselves: that is leaving.
    assert remove(api, organization_id, owner_id).status_code == 403
    assert remove(api, organization_id, member_id).status_code == 204
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner"}


@pytest.mark.req("CASE-ORG-026")
def test_the_last_owner_cannot_leave_or_be_removed_even_with_other_members(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    admin_id, admin_address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner"), (admin_id, "admin")])
    sign_in(api, owner_address)

    left = leave(api, organization_id)
    removed_by_self = remove(api, organization_id, owner_id)

    assert (left.status_code, left.json()["code"]) == (409, "conflict")
    assert removed_by_self.status_code == 409
    # An admin never removes an owner, so the rule is not reached from their side: `403`.
    api.cookies.clear()
    sign_in(api, admin_address)
    assert remove(api, organization_id, owner_id).status_code == 403
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner", admin_id: "admin"}


@pytest.mark.req("CASE-ORG-026")
def test_an_owner_removes_another_owner_and_the_last_one_leaving_deletes_the_organization(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    first_id, address = create_account(cloned_database)
    second_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(first_id, "owner"), (second_id, "owner")]
    )
    sign_in(api, address)

    assert remove(api, organization_id, second_id).status_code == 204
    assert roles_of(cloned_database, organization_id) == {first_id: "owner"}
    # Alone now, the last owner leaving deletes the organization, once its name is typed (C11).
    assert leave(api, organization_id).status_code == 422
    assert leave(api, organization_id, "Acme").status_code == 204
    assert counts_for(cloned_database, organization_id) == (0, 0, 0)


@pytest.mark.req("CASE-ORG-026")
def test_nobody_leaves_a_personal_organization(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = add_personal_organization(cloned_database, account_id)
    sign_in(api, address)

    left = leave(api, organization_id)

    assert (left.status_code, left.json()["code"]) == (409, "conflict")
    assert roles_of(cloned_database, organization_id) == {account_id: "owner"}


@pytest.mark.req("CASE-ORG-027")
def test_a_removed_member_loses_access_at_the_next_request_and_keeps_their_account(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    member_id, member_address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (member_id, "member")]
    )
    sign_in(api, member_address)
    assert api.get(f"{ORGANIZATIONS}/{organization_id}").status_code == 200
    with build_api(cloned_database) as other:
        sign_in(other, owner_address)
        assert remove(other, organization_id, member_id).status_code == 204

    # The same session, the next request: the membership is read again.
    after = api.get(f"{ORGANIZATIONS}/{organization_id}")

    assert (after.status_code, after.json()["code"]) == (404, "not_found")
    assert leave(api, organization_id).status_code == 404
    assert remove(api, organization_id, owner_id).status_code == 404
    # The member's session and account are untouched.
    assert api.post(ORGANIZATIONS, json={"name": "Mine"}).status_code == 201


@pytest.mark.req("CASE-ORG-027")
def test_an_account_with_no_place_and_a_stranger_get_the_same_404(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    stranger_id, _ = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, owner_address)

    assert remove(api, organization_id, stranger_id).status_code == 404
    assert remove(api, organization_id, new_id()).status_code == 404
    assert remove(api, new_id(), owner_id).status_code == 404
    assert remove(api, organization_id, "not-an-id").status_code == 422
    api.cookies.clear()
    assert leave(api, organization_id).status_code == 401


@pytest.mark.req("CASE-ORG-028")
@pytest.mark.parametrize("attempt", range(3))
def test_two_owners_who_leave_at_once_leave_one_owner_and_delete_nothing(
    cloned_database: ClonedDatabase, attempt: int
) -> None:
    first_id, first_address = create_account(cloned_database)
    second_id, second_address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(first_id, "owner"), (second_id, "owner")]
    )

    barrier = threading.Barrier(2)

    def cookie_of(client: TestClient, address: str) -> str:
        sign_in(client, address)
        cookie = f"session={client.cookies['session']}"
        client.cookies.clear()
        return cookie

    def leaving(client: TestClient, cookie: str) -> httpx.Response:
        barrier.wait(timeout=30)
        response: httpx.Response = client.post(
            f"{ORGANIZATIONS}/{organization_id}/leave", headers={"Cookie": cookie}
        )
        return response

    with build_api(cloned_database) as client, ThreadPoolExecutor(max_workers=2) as pool:
        first_cookie = cookie_of(client, first_address)
        second_cookie = cookie_of(client, second_address)
        results = [
            pool.submit(leaving, client, first_cookie),
            pool.submit(leaving, client, second_cookie),
        ]
        statuses = sorted(result.result().status_code for result in results)

    # The first leaves; the second is then the last member and typed no name: nothing is deleted.
    assert statuses == [204, 422]
    assert len(roles_of(cloned_database, organization_id)) == 1


@pytest.mark.req("CASE-ORG-028")
def test_a_departure_waits_for_the_organization_lock_and_checks_the_state_it_leaves(
    cloned_database: ClonedDatabase,
) -> None:
    first_id, first_address = create_account(cloned_database)
    second_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(first_id, "owner"), (second_id, "owner")]
    )

    async def scenario(client: TestClient) -> tuple[bool, int]:
        async with business_session(cloned_database) as session, session.begin():
            # Another change holds the organization and takes the second owner's place away.
            await lock_organization(session, uuid.UUID(organization_id))
            await session.execute(
                sa.text("DELETE FROM memberships WHERE account_id = :account"),
                {"account": uuid.UUID(second_id)},
            )
            request = asyncio.create_task(asyncio.to_thread(leave, client, organization_id))
            await asyncio.sleep(1.0)
            waited = not request.done()
        return waited, (await request).status_code

    with build_api(cloned_database) as client:
        sign_in(client, first_address)
        waited, status = asyncio.run(scenario(client))

    assert waited
    # Alone once the other change committed, the owner is the last member: without the name typed
    # the departure deletes nothing.
    assert status == 422
    assert roles_of(cloned_database, organization_id) == {first_id: "owner"}


@pytest.mark.req("CASE-ORG-029")
def test_the_application_role_may_delete_what_an_organization_deletion_needs_and_no_more(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    create(api)

    async def run(sql: str) -> None:
        async with business_session(cloned_database) as session:
            await session.execute(sa.text(sql))
            await session.commit()

    asyncio.run(run("DELETE FROM memberships"))
    asyncio.run(run("DELETE FROM invitations"))
    asyncio.run(run("DELETE FROM organizations"))
    assert owner_query(cloned_database, "SELECT count(*) FROM memberships") == [(0,)]
    assert owner_query(cloned_database, "SELECT count(*) FROM organizations") == [(0,)]
    # Nothing else is deleted: the accounts are the package's, never the application's.
    with pytest.raises(DBAPIError, match="permission denied"):
        asyncio.run(run("DELETE FROM accounts"))


def delete_organization(api: TestClient, organization_id: str, name: str) -> httpx.Response:
    response: httpx.Response = api.post(
        f"{ORGANIZATIONS}/{organization_id}/delete", json={"name": name}
    )
    return response


def add_invitation(database: ClonedDatabase, organization_id: str, invited_by: str) -> None:
    owner_query(
        database,
        "INSERT INTO invitations (id, organization_id, email, role, token_hash, invited_by,"  # noqa: S608
        " language, expires_at) VALUES"
        f" ('{new_id()}', '{organization_id}', 'invited@example.org', 'member',"
        f" sha256(convert_to(gen_random_uuid()::text, 'UTF8')), '{invited_by}', 'en', now() + interval '7 days')",
    )


def counts_for(database: ClonedDatabase, organization_id: str) -> tuple[int, int, int]:
    """The organization's rows, its memberships and its invitations."""
    organizations = owner_query(
        database,
        f"SELECT count(*) FROM organizations WHERE id = '{organization_id}'",  # noqa: S608
    )
    memberships = owner_query(
        database,
        f"SELECT count(*) FROM memberships WHERE organization_id = '{organization_id}'",  # noqa: S608
    )
    invitations = owner_query(
        database,
        f"SELECT count(*) FROM invitations WHERE organization_id = '{organization_id}'",  # noqa: S608
    )
    return (
        int(str(organizations[0][0])),
        int(str(memberships[0][0])),
        int(str(invitations[0][0])),
    )


@pytest.mark.req("CASE-ORG-030")
def test_an_owner_deletes_the_organization_with_its_members_and_invitations_and_nothing_else(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    member_id, member_address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (member_id, "member")]
    )
    other_id = team_organization(cloned_database, [(owner_id, "owner")])
    personal_id = add_personal_organization(cloned_database, owner_id)
    add_invitation(cloned_database, organization_id, owner_id)
    add_invitation(cloned_database, other_id, owner_id)
    sign_in(api, address)

    deleted = delete_organization(api, organization_id, "Acme")

    assert deleted.status_code == 204
    assert deleted.content == b""
    assert deleted.headers["cache-control"] == "private, no-store"
    assert counts_for(cloned_database, organization_id) == (0, 0, 0)
    assert counts_for(cloned_database, other_id) == (1, 1, 1)
    assert counts_for(cloned_database, personal_id) == (1, 1, 0)
    # The accounts are untouched, and the organization is a 404 for everyone now.
    assert owner_query(cloned_database, "SELECT count(*) FROM accounts") == [(2,)]
    assert api.get(f"{ORGANIZATIONS}/{organization_id}").status_code == 404
    api.cookies.clear()
    sign_in(api, member_address)
    assert api.get(f"{ORGANIZATIONS}/{organization_id}").status_code == 404


@pytest.mark.req("CASE-ORG-031")
def test_the_name_is_typed_to_confirm_and_a_wrong_one_deletes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, address)

    for wrong in ("", "acme", "Acme Inc", "Other"):
        refused = delete_organization(api, organization_id, wrong)
        assert refused.status_code == 422, wrong
        assert refused.json()["code"] == "validation_failed"
        assert refused.json()["errors"][0]["location"] == ["body", "name"]
    assert api.post(f"{ORGANIZATIONS}/{organization_id}/delete", json={}).status_code == 422
    assert counts_for(cloned_database, organization_id) == (1, 1, 0)

    # The spaces around what was typed do not count.
    assert delete_organization(api, organization_id, "  Acme ").status_code == 204


@pytest.mark.req("CASE-ORG-032")
@pytest.mark.parametrize("role", ["admin", "member"])
def test_only_an_owner_deletes_an_organization(
    api: TestClient, cloned_database: ClonedDatabase, role: str
) -> None:
    owner_id, _ = create_account(cloned_database)
    caller_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner"), (caller_id, role)])
    sign_in(api, address)

    refused = delete_organization(api, organization_id, "Acme")

    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert counts_for(cloned_database, organization_id) == (1, 2, 0)


@pytest.mark.req("CASE-ORG-032")
def test_the_personal_organization_is_never_deleted_alone(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = add_personal_organization(cloned_database, account_id)
    sign_in(api, address)

    refused = delete_organization(api, organization_id, "")

    assert (refused.status_code, refused.json()["code"]) == (409, "conflict")
    assert counts_for(cloned_database, organization_id) == (1, 1, 0)


@pytest.mark.req("CASE-ORG-033")
def test_a_deletion_needs_a_recent_proof_of_identity_and_a_session(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    stranger_id, stranger_address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])

    assert delete_organization(api, organization_id, "Acme").status_code == 401

    sign_in(api, stranger_address)
    owner_query(
        cloned_database,
        "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'"  # noqa: S608
        f" WHERE account_id = '{stranger_id}'",
    )
    # A non-member is a 404 whatever the age of the proof.
    assert delete_organization(api, organization_id, "Acme").status_code == 404

    api.cookies.clear()
    sign_in(api, address)
    owner_query(
        cloned_database,
        "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'"  # noqa: S608
        f" WHERE account_id = '{owner_id}'",
    )
    stale = delete_organization(api, organization_id, "Acme")

    assert (stale.status_code, stale.json()["code"]) == (403, "reauthentication_required")
    assert counts_for(cloned_database, organization_id) == (1, 1, 0)


@pytest.mark.req("CASE-ORG-034")
def test_a_deletion_waits_for_the_organization_lock_and_checks_the_state_it_leaves(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    other_id, _ = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner"), (other_id, "owner")])

    async def scenario(client: TestClient) -> tuple[bool, int]:
        async with business_session(cloned_database) as session, session.begin():
            # Another change holds the organization and takes the caller's ownership away.
            await lock_organization(session, uuid.UUID(organization_id))
            await session.execute(
                sa.text("UPDATE memberships SET role = 'member' WHERE account_id = :account"),
                {"account": uuid.UUID(owner_id)},
            )
            request = asyncio.create_task(
                asyncio.to_thread(delete_organization, client, organization_id, "Acme")
            )
            await asyncio.sleep(1.0)
            waited = not request.done()
        return waited, (await request).status_code

    with build_api(cloned_database) as client:
        sign_in(client, owner_address)
        waited, status = asyncio.run(scenario(client))

    assert waited
    assert status == 403
    assert counts_for(cloned_database, organization_id) == (1, 2, 0)
