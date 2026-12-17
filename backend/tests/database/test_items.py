"""Items on a real database: scoping, permissions, instants, paging and deletion (C03, ADR-0044).

Each test works on its own copy of the migrated database, with the real roles. The cases a client
can see from outside are in `conformance/items/`; these need members who are not owners, a session
time zone, the database's own refusals or the rows of an organization that is gone.
"""

import asyncio
import datetime as dt
import re
import uuid
from collections.abc import Callable, Iterator

import httpx
import pytest
import sqlalchemy as sa
from csrf_proof import CSRF_PROOF
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from httpx import Response
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_audit_events import build_api, create_account, new_id, sign_in, team_organization

import app.core.database as database_module
from app.core.pagination import Position, context_hash, encode_cursor
from app.platform.organizations.service import lock_organization

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

INSTANT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$")
FIRST_VERSION = {"If-Match": '"1"'}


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


async def session_time_zone(database: ClonedDatabase) -> str:
    async with business_session(database) as session:
        return str(await session.scalar(sa.text("SHOW TimeZone")))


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
    refused = api.delete(f"{items_of(organization_id)}/{first}", headers=FIRST_VERSION)
    assert refused.status_code == 403
    assert count_items(cloned_database, organization_id) == 3

    api.cookies.clear()
    sign_in(api, admin_address)
    assert (
        api.delete(f"{items_of(organization_id)}/{second}", headers=FIRST_VERSION).status_code
        == 204
    )
    api.cookies.clear()
    sign_in(api, owner_address)
    assert (
        api.delete(f"{items_of(organization_id)}/{third}", headers=FIRST_VERSION).status_code == 204
    )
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
        assert asyncio.run(session_time_zone(cloned_database)) == "Pacific/Auckland"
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
    ids = [add_item(cloned_database, organization_id, account_id, s) for s in (1, 2, 3, 3, 4)]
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

    # Newest first, the two items of one instant in descending identifier order, and the page
    # boundary falls between them.
    tied = sorted(ids[2:4], reverse=True)
    assert seen == [ids[4], *tied, ids[1], ids[0]]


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
def test_the_application_role_may_read_insert_and_delete_items_but_not_change_their_owner(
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
        f"UPDATE items SET created_by = created_by WHERE id = '{item_id}'",  # noqa: S608
        "TRUNCATE items",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            asyncio.run(run(statement))


def create_status(client: TestClient, organization_id: str) -> int:
    status: int = client.post(items_of(organization_id), json={"title": "Late"}).status_code
    return status


@pytest.mark.req("CASE-ITEMS-009")
def test_a_member_removed_while_an_item_is_being_created_creates_nothing(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id, _ = create_account(cloned_database)
    member_id, member_address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (member_id, "member")]
    )

    async def scenario(client: TestClient) -> tuple[bool, int]:
        # The route is started after the lock is held, so it meets the removal in progress.
        async with business_session(cloned_database) as session, session.begin():
            await lock_organization(session, uuid.UUID(organization_id))
            await session.execute(
                sa.text("DELETE FROM memberships WHERE account_id = :account"),
                {"account": uuid.UUID(member_id)},
            )
            request = asyncio.create_task(asyncio.to_thread(create_status, client, organization_id))
            await asyncio.sleep(1.0)
            waited = not request.done()
        return waited, await request

    with build_api(cloned_database) as client:
        sign_in(client, member_address)
        waited, status = asyncio.run(scenario(client))

    assert waited
    assert status == 404
    assert count_items(cloned_database, organization_id) == 0


@pytest.mark.req("CASE-ITEMS-009")
def test_an_item_created_while_its_organization_is_deleted_is_a_not_found_not_a_failure(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])

    async def scenario(client: TestClient) -> tuple[bool, int]:
        async with business_session(cloned_database) as session, session.begin():
            await lock_organization(session, uuid.UUID(organization_id))
            request = asyncio.create_task(asyncio.to_thread(create_status, client, organization_id))
            await asyncio.sleep(1.0)
            waited = not request.done()
            await session.execute(sa.text("DELETE FROM memberships"))
            await session.execute(sa.text("DELETE FROM organizations"))
        return waited, await request

    with build_api(cloned_database) as client:
        sign_in(client, address)
        waited, status = asyncio.run(scenario(client))

    assert waited
    assert status == 404


@pytest.mark.req("CASE-ITEMS-010")
def test_a_deletion_that_fails_after_the_cleanup_keeps_the_items(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    add_item(cloned_database, organization_id, owner_id)

    async def failing_event(*_: object, **__: object) -> None:
        message = "the audit event cannot be written"
        raise RuntimeError(message)

    monkeypatch.setattr("app.platform.organizations.routes.record_event", failing_event)
    with build_api(cloned_database) as client:
        sign_in(client, address)
        with pytest.raises(RuntimeError, match="audit event"):
            client.post(f"/api/orgs/{organization_id}/delete", json={"name": "Acme"})

    assert count_items(cloned_database, organization_id) == 1


@pytest.mark.req("CASE-ITEMS-011")
def test_the_application_hands_the_items_cleanup_to_the_organizations_deletion(
    cloned_database: ClonedDatabase,
) -> None:
    from app.features.items.service import delete_items_of_organization

    with build_api(cloned_database) as client:
        assert delete_items_of_organization in client.app.state.organization_cleanups  # type: ignore[attr-defined]


@pytest.mark.req("CASE-ITEMS-008")
def test_the_application_role_holds_exactly_the_rights_declared(
    cloned_database: ClonedDatabase,
) -> None:
    async def held() -> set[str]:
        async with business_session(cloned_database) as session:
            rows = await session.execute(
                sa.text(
                    "SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE',"
                    "'REFERENCES','TRIGGER']) AS p WHERE has_table_privilege(current_user, 'items', p)"
                )
            )
            return {str(row[0]) for row in rows}

    assert asyncio.run(held()) == {"SELECT", "INSERT", "DELETE"}  # `UPDATE` is by column only


def ordered_ids(client: TestClient, organization_id: str, sort: str, limit: int) -> list[str]:
    """Every id of the list in the order asked, read page by page."""
    seen: list[str] = []
    cursor = None
    for _ in range(100):
        query = {"sort": sort, "limit": limit, **({"cursor": cursor} if cursor else {})}
        response = client.get(items_of(organization_id), params=query)
        assert response.status_code == 200
        body = response.json()
        seen.extend(item["id"] for item in body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            return seen
    raise AssertionError("the pages never ended")


def add_titled_item(
    database: ClonedDatabase, organization_id: str, account_id: str, title: str, second: int
) -> str:
    item_id = new_id()
    owner_query(
        database,
        "INSERT INTO items (id, organization_id, created_by, title, created_at, updated_at)"  # noqa: S608
        f" VALUES ('{item_id}', '{organization_id}', '{account_id}', '{title}',"
        f" timestamptz '2026-12-01 10:00:00+00' + interval '{second} seconds',"
        f" timestamptz '2026-12-01 10:00:00+00' + interval '{second} seconds')",
    )
    return item_id


@pytest.mark.req("CASE-ITEMS-012")
def test_each_declared_order_pages_in_that_order_with_ties_broken_by_identifier(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "member")])
    # Two items share a title, two share an instant: every tie-breaker is used at a page boundary.
    rows = [
        (
            add_titled_item(cloned_database, organization_id, account_id, title, second),
            title,
            second,
        )
        for title, second in (("pear", 1), ("apple", 2), ("pear", 3), ("fig", 3), ("apple", 2))
    ]
    sign_in(api, address)

    def expected(key: object, reverse: bool) -> list[str]:
        return [row[0] for row in sorted(rows, key=key, reverse=reverse)]  # type: ignore[call-overload]

    newest = expected(lambda r: (r[2], r[0]), True)
    oldest = expected(lambda r: (r[2], r[0]), False)
    by_title = [row[0] for row in sorted(rows, key=lambda r: (r[1], -r[2], _reverse_text(r[0])))]
    for size in (1, 2, 5):
        assert ordered_ids(api, organization_id, "-created_at", size) == newest
        assert ordered_ids(api, organization_id, "created_at", size) == oldest
        assert ordered_ids(api, organization_id, "title,-created_at", size) == by_title


def _reverse_text(value: str) -> tuple[int, ...]:
    """A sort key that orders strings descending (identifiers are lowercase hex and dashes)."""
    return tuple(-ord(character) for character in value)


@pytest.mark.req("CASE-ITEMS-013")
def test_a_forged_cursor_of_the_title_order_without_a_title_is_refused(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "member")])
    sign_in(api, address)
    binding = context_hash("items_list", organization_id, "title,-created_at")
    forged = encode_cursor(
        Position(dt.datetime(2026, 12, 1, tzinfo=dt.UTC), uuid.UUID(new_id())), binding
    )

    refused = api.get(
        items_of(organization_id), params={"sort": "title,-created_at", "cursor": forged}
    )

    assert refused.status_code == 422
    assert refused.json()["errors"][0]["location"] == ["query", "cursor"]


@pytest.mark.req("CASE-ITEMS-017")
@pytest.mark.parametrize("title", ["\u6f22" * 200, '"' * 200, "\U0001f600" * 200])
def test_the_title_order_pages_past_a_title_as_long_as_allowed_in_any_script(
    api: TestClient, cloned_database: ClonedDatabase, title: str
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "member")])
    sign_in(api, address)
    for suffix in ("a", "b", "c"):
        created = api.post(items_of(organization_id), json={"title": title[:-1] + suffix})
        assert created.status_code == 201

    walked = ordered_ids(api, organization_id, "title,-created_at", 1)

    assert len(walked) == 3


@pytest.mark.req("CASE-ITEMS-014")
def test_a_walk_through_the_pages_loses_and_repeats_nothing_when_items_are_added_between(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "member")])
    original = [add_item(cloned_database, organization_id, account_id, s) for s in range(1, 7)]
    sign_in(api, address)

    first = api.get(items_of(organization_id), params={"limit": 2}).json()
    # Items newer than everything seen arrive while the reader is on its first page.
    arrived = [add_item(cloned_database, organization_id, account_id, s) for s in (20, 21)]
    seen = [item["id"] for item in first["items"]]
    cursor = first["next_cursor"]
    while cursor is not None:
        page = api.get(items_of(organization_id), params={"limit": 2, "cursor": cursor}).json()
        seen.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]

    assert seen == list(reversed(original))
    assert not set(arrived) & set(seen)
    assert len(seen) == len(set(seen))


@pytest.mark.req("CASE-ITEMS-015")
@pytest.mark.parametrize("sort", ["-created_at", "created_at", "title,-created_at"])
def test_each_declared_order_is_served_by_an_index(
    cloned_database: ClonedDatabase, sort: str
) -> None:
    account_id, _ = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "member")])
    for second in range(1, 4):
        add_item(cloned_database, organization_id, account_id, second)
    order = {
        "-created_at": "created_at DESC, id DESC",
        "created_at": "created_at, id",
        "title,-created_at": "title, created_at DESC, id DESC",
    }[sort]

    engine = sa.create_engine(cloned_database.owner_url)
    try:
        with engine.begin() as connection:
            # Sequential scans and explicit sorts off: a plan without an index has no way out.
            connection.execute(sa.text("SET LOCAL enable_seqscan = off"))
            connection.execute(sa.text("SET LOCAL enable_sort = off"))
            plan = connection.execute(
                sa.text(
                    "EXPLAIN SELECT id FROM items"  # noqa: S608
                    f" WHERE organization_id = '{organization_id}' ORDER BY {order} LIMIT 10"
                )
            ).all()
    finally:
        engine.dispose()

    text = " ".join(str(row[0]) for row in plan)
    assert "Index" in text
    assert "Seq Scan" not in text
    assert "Sort" not in text


# The bound of SQL statements one request may run, per endpoint (ADR-0050). It is the measured
# number, and a request that grows past it (an N+1 for one) fails here. The deletion's three more
# than the update's are the attachments' (a savepoint, its release and the links' deletion); the
# files are marked in one more statement per attachment, which these items do not have.
QUERY_BOUND = {"create": 5, "list": 4, "get": 4, "update": 6, "delete": 9}
VERSION_2 = {"If-Match": '"2"'}


def sql_statements(spans: InMemorySpanExporter) -> int:
    return sum(
        1 for span in spans.get_finished_spans() if "db.statement" in (span.attributes or {})
    )


@pytest.mark.req("CASE-ITEMS-016")
def test_no_items_endpoint_runs_more_queries_than_its_bound_whatever_the_number_of_items(
    api: TestClient, cloned_database: ClonedDatabase, spans: InMemorySpanExporter
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "owner")])
    sign_in(api, address)

    def measure(call: Callable[[], Response]) -> int:
        spans.clear()
        response = call()
        assert response.status_code < 300
        return sql_statements(spans)

    def run(items_before: int) -> dict[str, int]:
        for second in range(items_before):
            add_item(cloned_database, organization_id, account_id, 100 + second)
        created = measure(lambda: api.post(items_of(organization_id), json={"title": "N"}))
        listed = api.get(items_of(organization_id)).json()["items"]
        target = listed[0]["id"]
        return {
            "create": created,
            "list": measure(lambda: api.get(items_of(organization_id), params={"limit": 50})),
            "get": measure(lambda: api.get(f"{items_of(organization_id)}/{target}")),
            "update": measure(
                lambda: api.patch(
                    f"{items_of(organization_id)}/{target}",
                    json={"title": "Renamed"},
                    headers=FIRST_VERSION,
                )
            ),
            "delete": measure(
                lambda: api.delete(f"{items_of(organization_id)}/{target}", headers=VERSION_2)
            ),
        }

    few = run(1)
    many = run(30)

    # Equal to the bound: a count of zero (spans not recorded) or one that fell would show too.
    assert few == QUERY_BOUND
    assert many == QUERY_BOUND
    # The count does not follow the number of items or of items on the page.
    assert many == few


def item_url(organization_id: str, item_id: str) -> str:
    return f"{items_of(organization_id)}/{item_id}"


def tag(version: int) -> dict[str, str]:
    return {"If-Match": f'"{version}"'}


@pytest.fixture
def owned_item(api: TestClient, cloned_database: ClonedDatabase) -> tuple[str, str, str]:
    """A signed-in owner, an organization and an item at version 1 with a title and a description."""
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, address)
    created = api.post(
        items_of(organization_id), json={"title": "Chair", "description": "Oak"}
    ).json()
    return organization_id, created["id"], address


@pytest.mark.req("CASE-ITEMS-018")
def test_the_application_role_changes_only_the_columns_an_edit_writes(
    cloned_database: ClonedDatabase,
) -> None:
    async def held(column: str) -> bool:
        async with business_session(cloned_database) as session:
            return bool(
                await session.scalar(
                    sa.text("SELECT has_column_privilege(current_user, 'items', :c, 'UPDATE')"),
                    {"c": column},
                )
            )

    edited = {"title", "description", "version", "updated_at"}
    columns = {"id", "organization_id", "created_by", "created_at", *edited}
    assert {c for c in columns if asyncio.run(held(c))} == edited


@pytest.mark.req("CASE-ITEMS-019")
def test_a_patch_changes_only_the_fields_it_names_and_bumps_the_version(
    api: TestClient, owned_item: tuple[str, str, str]
) -> None:
    organization_id, item_id, _ = owned_item
    before = api.get(item_url(organization_id, item_id))
    assert before.headers["etag"] == '"1"'

    renamed = api.patch(
        item_url(organization_id, item_id), json={"title": " Stool "}, headers=tag(1)
    )

    assert renamed.status_code == 200
    body = renamed.json()
    assert (body["title"], body["description"], body["version"]) == ("Stool", "Oak", 2)
    assert renamed.headers["etag"] == '"2"'
    assert body["created_at"] == before.json()["created_at"]
    assert body["updated_at"] > before.json()["updated_at"]
    assert api.get(item_url(organization_id, item_id)).json() == body

    cleared = api.patch(
        item_url(organization_id, item_id), json={"description": None}, headers=tag(2)
    )
    assert (cleared.json()["title"], cleared.json()["description"]) == ("Stool", None)
    assert cleared.json()["version"] == 3

    nothing = api.patch(item_url(organization_id, item_id), json={}, headers=tag(3))
    assert nothing.status_code == 200
    assert nothing.json() == cleared.json()


@pytest.mark.req("CASE-ITEMS-020")
def test_a_patch_from_a_stale_version_is_refused_and_the_first_change_stands(
    api: TestClient, owned_item: tuple[str, str, str]
) -> None:
    organization_id, item_id, _ = owned_item
    url = item_url(organization_id, item_id)

    first = api.patch(url, json={"title": "Alice"}, headers=tag(1))
    second = api.patch(url, json={"title": "Bob"}, headers=tag(1))

    assert first.status_code == 200
    assert second.status_code == 412
    assert second.json()["code"] == "precondition_failed"
    assert api.get(url).json()["title"] == "Alice"
    # `*` and a tag that is no version name no version.
    for header in ("*", '"x"', "abc", '"99999999999"'):
        assert api.patch(url, json={"title": "C"}, headers={"If-Match": header}).status_code == 412


@pytest.mark.req("CASE-ITEMS-021")
def test_a_patch_without_if_match_is_428_and_a_weak_tag_is_accepted(
    api: TestClient, owned_item: tuple[str, str, str]
) -> None:
    organization_id, item_id, _ = owned_item
    url = item_url(organization_id, item_id)

    missing = api.patch(url, json={"title": "Stool"})
    weak = api.patch(url, json={"title": "Stool"}, headers={"If-Match": 'W/"1"'})

    assert (missing.status_code, missing.json()["code"]) == (428, "precondition_required")
    assert weak.status_code == 200
    assert weak.headers["etag"] == '"2"'


@pytest.mark.req("CASE-ITEMS-022")
def test_a_patch_refuses_a_null_title_and_fields_it_does_not_know(
    api: TestClient, owned_item: tuple[str, str, str]
) -> None:
    organization_id, item_id, _ = owned_item
    url = item_url(organization_id, item_id)

    for body, field in (
        ({"title": None}, "title"),
        ({"title": ""}, "title"),
        ({"description": "x" * 5001}, "description"),
        ({"version": 5}, "version"),
        ({"created_by": new_id()}, "created_by"),
    ):
        response = api.patch(url, json=body, headers=tag(1))
        assert response.status_code == 422, body
        assert response.json()["errors"][0]["location"] == ["body", field]
    assert api.get(url).json()["version"] == 1


@pytest.mark.req("CASE-ITEMS-023")
def test_a_delete_needs_the_current_version(
    api: TestClient, cloned_database: ClonedDatabase, owned_item: tuple[str, str, str]
) -> None:
    organization_id, item_id, _ = owned_item
    url = item_url(organization_id, item_id)
    api.patch(url, json={"title": "Stool"}, headers=tag(1))

    assert api.delete(url).status_code == 428
    assert api.delete(url, headers=tag(1)).status_code == 412
    assert count_items(cloned_database, organization_id) == 1
    assert api.delete(url, headers={"If-Match": 'W/"2"'}).status_code == 204
    assert api.delete(url, headers=tag(2)).status_code == 404


@pytest.mark.req("CASE-ITEMS-024")
def test_every_role_edits_and_the_refusals_come_before_the_version(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, _ = create_account(cloned_database)
    member_id, member_address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (member_id, "member")]
    )
    item_id = add_item(cloned_database, organization_id, owner_id)
    url = item_url(organization_id, item_id)

    sign_in(api, member_address)
    assert api.patch(url, json={"title": "Edited"}).status_code == 428
    assert api.patch(url, json={"title": "Edited"}, headers=tag(1)).status_code == 200
    # An item of another organization and an unknown one are `404` before the version is asked.
    other = team_organization(cloned_database, [(member_id, "member")])
    assert api.patch(item_url(other, item_id), json={"title": "x"}).status_code == 404
    assert api.patch(item_url(organization_id, new_id()), json={"title": "x"}).status_code == 404


@pytest.mark.req("CASE-ITEMS-025")
def test_two_changes_made_from_one_version_never_both_succeed(
    api: TestClient, owned_item: tuple[str, str, str]
) -> None:
    organization_id, item_id, _ = owned_item
    url = item_url(organization_id, item_id)

    async def race() -> list[int]:
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies=api.cookies,
            headers=CSRF_PROOF,
        ) as client:
            answers = await asyncio.gather(
                *(client.patch(url, json={"title": f"T{n}"}, headers=tag(1)) for n in range(6))
            )
        return sorted(a.status_code for a in answers)

    assert asyncio.run(race()) == [200, 412, 412, 412, 412, 412]
    assert api.get(url).json()["version"] == 2
