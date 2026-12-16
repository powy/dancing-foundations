"""Items on a real database: scoping, permissions, instants, paging and deletion (C03, ADR-0044).

Each test works on its own copy of the migrated database, with the real roles. The cases a client
can see from outside are in `conformance/items/`; these need members who are not owners, a session
time zone, the database's own refusals or the rows of an organization that is gone.
"""

import re
from collections.abc import Iterator

import pytest
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_audit_events import build_api, create_account, new_id, sign_in, team_organization

import app.core.database as database_module

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

INSTANT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$")


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with build_api(cloned_database) as client:
        yield client


def items_of(organization_id: str) -> str:
    return f"/api/orgs/{organization_id}/items"


def add_item(
    database: ClonedDatabase, organization_id: str, account_id: str, second: int = 0
) -> str:
    item_id = new_id()
    owner_query(
        database,
        "INSERT INTO items (id, organization_id, created_by, title, created_at, updated_at)"  # noqa: S608
        f" VALUES ('{item_id}', '{organization_id}', '{account_id}', 'Item {second}',"
        f" timestamptz '2026-12-01 10:00:00+00' + interval '{second} seconds',"
        f" timestamptz '2026-12-01 10:00:00+00' + interval '{second} seconds')",
    )
    return item_id


def count_items(database: ClonedDatabase, organization_id: str) -> int:
    rows = owner_query(
        database,
        f"SELECT count(*) FROM items WHERE organization_id = '{organization_id}'",  # noqa: S608
    )
    return int(str(rows[0][0]))


@pytest.mark.req("CASE-ITEMS-001")
@pytest.mark.parametrize("role", ["owner", "admin", "member"])
def test_every_role_creates_reads_and_lists(
    api: TestClient, cloned_database: ClonedDatabase, role: str
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, role)])
    sign_in(api, address)

    created = api.post(items_of(organization_id), json={"title": "  Chair ", "description": "Oak"})

    assert created.status_code == 201
    body = created.json()
    assert body["title"] == "Chair"
    assert body["created_by"] == account_id
    assert body["version"] == 1
    assert created.headers["location"] == f"{items_of(organization_id)}/{body['id']}"
    assert api.get(f"{items_of(organization_id)}/{body['id']}").json() == body
    assert api.get(items_of(organization_id)).json()["items"] == [body]


@pytest.mark.req("CASE-ITEMS-002")
def test_only_owners_and_admins_delete(api: TestClient, cloned_database: ClonedDatabase) -> None:
    owner_id, owner_address = create_account(cloned_database)
    admin_id, admin_address = create_account(cloned_database)
    member_id, member_address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (admin_id, "admin"), (member_id, "member")]
    )
    first = add_item(cloned_database, organization_id, member_id, 1)
    second = add_item(cloned_database, organization_id, member_id, 2)
    third = add_item(cloned_database, organization_id, member_id, 3)

    sign_in(api, member_address)
    refused = api.delete(f"{items_of(organization_id)}/{first}")
    assert refused.status_code == 403
    assert count_items(cloned_database, organization_id) == 3

    api.cookies.clear()
    sign_in(api, admin_address)
    assert api.delete(f"{items_of(organization_id)}/{second}").status_code == 204
    api.cookies.clear()
    sign_in(api, owner_address)
    assert api.delete(f"{items_of(organization_id)}/{third}").status_code == 204
    assert count_items(cloned_database, organization_id) == 1


@pytest.mark.req("CASE-ITEMS-003")
def test_a_session_time_zone_other_than_utc_changes_no_instant(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The connection's time zone is UTC (ADR-0063); here it is not, and the answer must not show it.
    monkeypatch.setattr(database_module, "UTC_CONNECTION_OPTIONS", "-c timezone=Pacific/Auckland")
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "owner")])
    item_id = add_item(cloned_database, organization_id, account_id, 5)
    with build_api(cloned_database) as client:
        sign_in(client, address)
        read = client.get(f"{items_of(organization_id)}/{item_id}").json()
        created = client.post(items_of(organization_id), json={"title": "New"}).json()

    assert read["created_at"] == "2026-12-01T10:00:05.000000Z"
    assert read["updated_at"] == "2026-12-01T10:00:05.000000Z"
    assert INSTANT.match(created["created_at"])
    assert INSTANT.match(created["updated_at"])


@pytest.mark.req("CASE-ITEMS-004")
def test_the_list_pages_without_a_gap_or_a_repeat_and_ties_break_by_identifier(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "member")])
    other_id = team_organization(cloned_database, [(account_id, "member")])
    ids = [add_item(cloned_database, organization_id, account_id, s) for s in (1, 2, 2, 3, 4)]
    add_item(cloned_database, other_id, account_id, 9)
    sign_in(api, address)

    seen: list[str] = []
    cursor = None
    while True:
        query = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        body = api.get(items_of(organization_id), params=query).json()
        seen.extend(item["id"] for item in body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert sorted(seen) == sorted(ids)
    assert len(seen) == len(set(seen)) == 5
    # Newest first.
    first_page = api.get(items_of(organization_id), params={"limit": 1}).json()["items"]
    assert first_page[0]["title"] == "Item 4"


@pytest.mark.req("CASE-ITEMS-005")
def test_deleting_an_organization_deletes_its_items_and_only_its_items(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    other_id = team_organization(cloned_database, [(owner_id, "owner")])
    for second in (1, 2):
        add_item(cloned_database, organization_id, owner_id, second)
    add_item(cloned_database, other_id, owner_id)
    sign_in(api, address)

    deleted = api.post(f"/api/orgs/{organization_id}/delete", json={"name": "Acme"})

    assert deleted.status_code == 204
    assert count_items(cloned_database, organization_id) == 0
    assert count_items(cloned_database, other_id) == 1


@pytest.mark.req("CASE-ITEMS-006")
def test_a_refused_deletion_of_an_organization_keeps_its_items(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    add_item(cloned_database, organization_id, owner_id)
    sign_in(api, address)

    refused = api.post(f"/api/orgs/{organization_id}/delete", json={"name": "Wrong"})

    assert refused.status_code == 422
    assert count_items(cloned_database, organization_id) == 1


@pytest.mark.req("CASE-ITEMS-007")
def test_the_database_refuses_what_the_routes_never_write(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id, _ = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    insert = (
        "INSERT INTO items (id, organization_id, created_by, title, description{extra})"  # noqa: S608
        " VALUES ('{id}', '{org}', '{by}', '{title}', {description}{values})"
    )

    def write(**fields: str) -> None:
        owner_query(
            cloned_database,
            insert.format(
                id=new_id(),
                org=fields.get("org", organization_id),
                by=fields.get("by", owner_id),
                title=fields.get("title", "Chair"),
                description=fields.get("description", "NULL"),
                extra="",
                values="",
            ),
        )

    write()
    for fault in (
        {"title": ""},
        {"title": "x" * 201},
        {"description": f"'{'x' * 5001}'"},
        {"org": new_id()},
        {"by": new_id()},
    ):
        with pytest.raises(IntegrityError):
            write(**fault)


@pytest.mark.req("CASE-ITEMS-008")
def test_the_application_role_may_read_insert_and_delete_items_but_not_change_them(
    cloned_database: ClonedDatabase,
) -> None:
    import asyncio

    from database_access import business_session
    from sqlalchemy import text

    owner_id, _ = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    item_id = add_item(cloned_database, organization_id, owner_id)

    async def run(statement: str) -> None:
        async with business_session(cloned_database) as session:
            await session.execute(text(statement))

    asyncio.run(run("SELECT count(*) FROM items"))
    asyncio.run(run(f"DELETE FROM items WHERE id = '{item_id}'"))  # noqa: S608
    for statement in (
        f"UPDATE items SET title = 'Other' WHERE id = '{item_id}'",  # noqa: S608
        "TRUNCATE items",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            asyncio.run(run(statement))
