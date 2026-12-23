"""The organization context on a real database (ADR-0054).

Every route under `/api/orgs/{organization_id}` goes through one dependency. The generic test below
walks the application's API document, so a route added later is covered without its own test.
"""

import re
import uuid
from collections.abc import Iterator
from typing import Annotated, Any

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi import Depends, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordHashParameters, hash_password
from pydantic import BaseModel, SecretStr
from sqlalchemy import delete as sql_delete

from app.core.config import Environment, Settings
from app.core.contract_route import api_router
from app.core.unit_of_work import engine_of, unit_of_work
from app.main import create_app
from app.platform.organizations.api import (
    OrganizationContext,
    organization_unit_of_work,
    require_organization_context,
)
from app.platform.organizations.models import Membership

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
SIGN_IN = "/api/auth/sign-in"
PREFIX = "/api/orgs/{organization_id}/"
UNDER_ORGANIZATION = re.compile(r"/api/orgs/\{organization_id\}(/.*)?")

probe = api_router()
Context = Annotated[OrganizationContext, Depends(require_organization_context)]


class ProbeBody(BaseModel):
    title: str


# One route per method, standing for the routes a feature adds: they only answer the context.
@probe.get(PREFIX + "probe", operation_id="probe_read")
async def read(context: Context) -> dict[str, str]:
    return {"role": context.role.value}


# The organization's own address, which the next features' routes (view, rename) will take.
@probe.get("/api/orgs/{organization_id}", operation_id="probe_organization")
async def organization(context: Context) -> dict[str, str]:
    return {"role": context.role.value}


@probe.post(PREFIX + "probe", operation_id="probe_create", status_code=201)
async def create(body: ProbeBody, context: Context) -> dict[str, str]:
    return {"role": context.role.value, "title": body.title}


@probe.patch(PREFIX + "probe", operation_id="probe_change")
async def change(body: ProbeBody, context: Context) -> dict[str, str]:
    return {"role": context.role.value}


@probe.delete(PREFIX + "probe", operation_id="probe_delete", status_code=204)
async def delete(context: Context) -> None:
    return None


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


def create_organization(database: ClonedDatabase, members: dict[str, str]) -> str:
    """A shared organization with the given members (account identifier -> role)."""
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, is_personal, name) VALUES"  # noqa: S608
        f" ('{organization_id}', false, 'Acme')",
    )
    for account_id, role in members.items():
        owner_query(
            database,
            "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"  # noqa: S608
            f" ('{new_id()}', '{organization_id}', '{account_id}', '{role}')",
        )
    return organization_id


@probe.post(PREFIX + "two-blocks", operation_id="probe_two_blocks")
async def two_blocks(request: Request, context: Context) -> dict[str, str]:
    """Two blocks of one request; the caller's membership ends between them (CASE-ORG-046)."""
    async with organization_unit_of_work(engine_of(request), context) as (_, first_role):
        pass
    async with unit_of_work(engine_of(request)) as session:
        await session.execute(
            sql_delete(Membership).where(
                Membership.organization_id == context.organization_id,
                Membership.account_id == context.account_id,
            )
        )
    async with organization_unit_of_work(engine_of(request), context) as (_, second_role):
        return {"first": first_role.value, "second": second_role.value}


def make_client(cloned_database: ClonedDatabase, **overrides: Any) -> Iterator[TestClient]:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
        **overrides,
    )
    application = create_app(settings)
    application.include_router(probe)
    with TestClient(application, headers=CSRF_PROOF) as client:
        yield client


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    yield from make_client(cloned_database)


@pytest.fixture
def unlimited_api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    yield from make_client(cloned_database, rate_limit_organization_refusal_max=10000)


@pytest.fixture
def limited_api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    yield from make_client(cloned_database, rate_limit_organization_refusal_max=3)


def sign_in(api: TestClient, address: str) -> None:
    assert api.post(SIGN_IN, json={"email": address, "password": PASSPHRASE}).status_code == 200


def body_without_request_id(response: httpx.Response) -> dict[str, Any]:
    body: dict[str, Any] = response.json()
    return {key: value for key, value in body.items() if key != "request_id"}


@pytest.mark.req("CASE-ORG-001")
def test_a_member_reaches_the_route_with_the_role_it_holds(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = create_organization(cloned_database, {account_id: "admin"})
    sign_in(api, address)

    response = api.get(f"/api/orgs/{organization_id}/probe")

    assert response.status_code == 200
    assert response.json() == {"role": "admin"}


@pytest.mark.req("CASE-ORG-002")
def test_a_non_member_and_an_unknown_organization_get_the_same_404(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    other_id, _ = create_account(cloned_database)
    foreign = create_organization(cloned_database, {other_id: "owner"})
    sign_in(api, address)
    own = create_organization(cloned_database, {account_id: "owner"})

    not_a_member = api.get(f"/api/orgs/{foreign}/probe")
    unknown = api.get(f"/api/orgs/{new_id()}/probe")

    assert api.get(f"/api/orgs/{own}/probe").status_code == 200
    assert not_a_member.status_code == unknown.status_code == 404
    assert body_without_request_id(not_a_member) == body_without_request_id(unknown)
    assert body_without_request_id(unknown)["code"] == "not_found"
    assert (
        not_a_member.headers["cache-control"]
        == unknown.headers["cache-control"]
        == "private, no-store"
    )
    assert not_a_member.headers["content-type"] == unknown.headers["content-type"]


@pytest.mark.req("CASE-ORG-003")
def test_a_removed_member_loses_access_at_the_next_request(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = create_organization(cloned_database, {account_id: "member"})
    sign_in(api, address)
    assert api.get(f"/api/orgs/{organization_id}/probe").status_code == 200

    owner_query(
        cloned_database,
        f"DELETE FROM memberships WHERE account_id = '{account_id}'",  # noqa: S608
    )

    assert api.get(f"/api/orgs/{organization_id}/probe").status_code == 404


@pytest.mark.req("CASE-ORG-004")
def test_no_session_is_a_401_before_any_membership_is_looked_for(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, _ = create_account(cloned_database)
    organization_id = create_organization(cloned_database, {account_id: "owner"})

    response = api.get(f"/api/orgs/{organization_id}/probe")

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


def api_routes(routes: list[Any]) -> list[APIRoute]:
    """Every route, with the routers the application included opened (FastAPI nests them)."""
    found: list[APIRoute] = []
    for route in routes:
        nested = getattr(route, "original_router", None)
        if nested is not None:
            found.extend(api_routes(nested.routes))
        elif isinstance(route, APIRoute):
            found.append(route)
    return found


def organization_operations(application_schema: dict[str, Any]) -> list[tuple[str, str, Any]]:
    """Every (method, path, operation) of the API document under an organization."""
    return [
        (method, path, operation)
        for path, item in application_schema["paths"].items()
        if UNDER_ORGANIZATION.fullmatch(path)
        for method, operation in item.items()
    ]


def code_of(response: httpx.Response) -> object:
    """The problem code of a response, or its status text when the body is not a problem."""
    try:
        return response.json().get("code")
    except ValueError:
        return f"no problem body (status {response.status_code})"


def valid_body(
    application_schema: dict[str, Any], operation: dict[str, Any]
) -> dict[str, Any] | None:
    """A body with every required field given a plain value of its type.

    The refusal does not depend on it: a route's dependencies run before its own body is read, so
    a guarded route answers 404 whatever the body. It keeps the request plausible all the same.
    """
    content = operation.get("requestBody", {}).get("content", {}).get("application/json")
    if content is None:
        return None
    schema = content["schema"]
    if "$ref" in schema:
        schema = application_schema["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
    plain = {"string": "x", "integer": 1, "number": 1, "boolean": True}
    return {
        name: plain.get(schema["properties"][name].get("type"))
        for name in schema.get("required", [])
    }


@pytest.mark.req("CASE-ORG-005")
def test_every_organization_route_of_the_api_document_answers_404_to_a_non_member(
    unlimited_api: TestClient, cloned_database: ClonedDatabase
) -> None:
    # One account is refused once per route: the limit on refusals must not end the walk early.
    api = unlimited_api
    schema = api.app.openapi()  # type: ignore[attr-defined]
    operations = organization_operations(schema)
    # The walk is only a proof if it finds the routes: the probe stands for the real ones.
    assert {method for method, _, _ in operations} >= {"get", "post", "patch", "delete"}
    _, address = create_account(cloned_database)
    owner_id, _ = create_account(cloned_database)
    organization_id = create_organization(cloned_database, {owner_id: "owner"})
    sign_in(api, address)

    answers = []
    headers = []
    for method, path, operation in operations:
        url = re.sub(
            r"\{[^}/]+\}", lambda _: new_id(), path.replace("{organization_id}", organization_id)
        )
        # A request otherwise valid, so the refusal is the membership's and no other (ADR-0054).
        body = valid_body(schema, operation)
        response = api.request(method.upper(), url, json=body)
        answers.append((method, path, response.status_code, code_of(response)))
        # Every answer under an organization is private, whatever refused it (ADR-0054).
        headers.append((method, path, response.headers.get("cache-control")))

    assert [answer for answer in answers if answer[2:] != (404, "not_found")] == []
    assert [h for h in headers if h[2] != "private, no-store"] == []


@pytest.mark.req("CASE-ORG-006")
def test_every_route_under_an_organization_goes_through_the_context_dependency(
    api: TestClient,
) -> None:
    def depends_on_context(dependant: Any) -> bool:
        return any(
            child.call is require_organization_context or depends_on_context(child)
            for child in dependant.dependencies
        )

    routes = [
        route
        for route in api_routes(api.app.routes)  # type: ignore[attr-defined]
        if UNDER_ORGANIZATION.fullmatch(route.path)
    ]

    assert routes
    assert [route.path for route in routes if not depends_on_context(route.dependant)] == []


@pytest.mark.req("CASE-ORG-046")
def test_a_member_removed_between_two_blocks_of_one_request_is_refused_at_the_second(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    owner_id, _ = create_account(cloned_database)
    organization_id = create_organization(cloned_database, {account_id: "admin", owner_id: "owner"})
    sign_in(api, address)

    response = api.post(f"/api/orgs/{organization_id}/two-blocks")

    # The dependency saw a member and the first block found the role; the second block asks again
    # under its own transaction and finds nothing, so its work never starts.
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert response.headers["cache-control"] == "private, no-store"
    assert api.get(f"/api/orgs/{organization_id}/probe").status_code == 404


@pytest.mark.req("CASE-ORG-047")
def test_repeated_refusals_of_organizations_are_limited_by_account(
    limited_api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    owner_id, _ = create_account(cloned_database)
    own = create_organization(cloned_database, {account_id: "member"})
    foreign = create_organization(cloned_database, {owner_id: "owner"})
    sign_in(limited_api, address)

    # Requests to its own organization are not counted, before or after the refusals.
    assert [limited_api.get(f"/api/orgs/{own}/probe").status_code for _ in range(4)] == [200] * 4
    refusals = [limited_api.get(f"/api/orgs/{foreign}/probe") for _ in range(3)]
    # An organization that does not exist counts against the same account, and is answered alike.
    limited = limited_api.get(f"/api/orgs/{new_id()}/probe")
    still_limited = limited_api.get(f"/api/orgs/{foreign}/probe")

    assert [response.status_code for response in refusals] == [404, 404, 404]
    assert limited.status_code == still_limited.status_code == 429
    assert limited.json()["code"] == "too_many_requests"
    assert body_without_request_id(limited) == body_without_request_id(still_limited)
    assert int(limited.headers["retry-after"]) > 0
    assert limited.headers["cache-control"] == "private, no-store"
    # Only refusals are counted: a member still reaches its own organization.
    assert limited_api.get(f"/api/orgs/{own}/probe").status_code == 200
    # Another account's counter is its own.
    _, other_address = create_account(cloned_database)
    limited_api.post("/api/auth/sign-out")
    sign_in(limited_api, other_address)
    assert limited_api.get(f"/api/orgs/{foreign}/probe").status_code == 404
