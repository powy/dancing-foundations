"""The Activity page's route on a real database: who may read, what it shows, how it pages (ADR-0077).

Each test works on its own copy of the migrated database. Events are written by the owner role,
as the routes' own would be, so the order and the contents are the test's to choose.
"""

import json
from collections.abc import Iterator

import pytest
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from test_audit_events import build_api, create_account, new_id, sign_in, team_organization

pytestmark = [pytest.mark.database, pytest.mark.real_commit]


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with build_api(cloned_database) as client:
        yield client


def add_event(
    database: ClonedDatabase,
    organization_id: str,
    minute: int,
    action: str = "organization.renamed",
    details: dict[str, str] | None = None,
) -> str:
    event_id = new_id()
    owner_query(
        database,
        "INSERT INTO audit_events (id, occurred_at, actor_type, organization_id, action, details)"  # noqa: S608
        f" VALUES ('{event_id}', timestamptz '2026-12-01 10:00:00+00' + interval '{minute} minutes',"
        f" 'system', '{organization_id}', '{action}', '{json.dumps(details or {})}'::jsonb)",
    )
    return event_id


def activity(organization_id: str) -> str:
    return f"/api/orgs/{organization_id}/activity"


@pytest.mark.req("CASE-ORG-036")
def test_an_owner_reads_the_events_newest_first_with_only_the_declared_details(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    other_organization = team_organization(cloned_database, [])
    older = add_event(cloned_database, organization_id, 1, "membership.invited", {"role": "admin"})
    newer = add_event(
        cloned_database,
        organization_id,
        2,
        "membership.invited",
        {"role": "member", "address": "someone@example.org"},
    )
    add_event(cloned_database, organization_id, 3, "organization.deleted")
    add_event(cloned_database, other_organization, 4)
    sign_in(api, address)

    response = api.get(activity(organization_id))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert [item["id"] for item in body["items"]] == [newer, older]
    assert body["items"][0]["details"] == {"role": "member"}
    assert body["items"][0]["occurred_at"] == "2026-12-01T10:02:00.000000Z"
    assert set(body["items"][0]) == {
        "id",
        "occurred_at",
        "actor_type",
        "actor_id",
        "action",
        "target_type",
        "target_id",
        "details",
    }
    assert body["next_cursor"] is None


@pytest.mark.req("CASE-ORG-035")
@pytest.mark.parametrize("role", ["admin", "member"])
def test_a_member_who_is_not_an_owner_is_refused(
    api: TestClient, cloned_database: ClonedDatabase, role: str
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, role)])
    add_event(cloned_database, organization_id, 1)
    sign_in(api, address)

    response = api.get(activity(organization_id))

    assert response.status_code == 403
    assert "items" not in response.json()


def test_a_non_member_and_an_unknown_organization_get_the_same_not_found(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    _, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [])
    sign_in(api, address)

    foreign = api.get(activity(organization_id))
    unknown = api.get(activity(new_id()))

    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json()["type"] == unknown.json()["type"]


def test_a_request_without_a_session_is_refused(api: TestClient) -> None:
    assert api.get(activity(new_id())).status_code == 401


@pytest.mark.req("CASE-ORG-037")
def test_the_pages_follow_one_another_without_a_gap_or_a_repeat(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    # Two events at the same instant: the identifier breaks the tie.
    ids = [add_event(cloned_database, organization_id, minute) for minute in (1, 2, 2, 3, 4)]
    sign_in(api, address)

    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        query = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        body = api.get(activity(organization_id), params=query).json()
        seen.extend(item["id"] for item in body["items"])
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert pages == 3
    assert sorted(seen) == sorted(ids)
    assert len(set(seen)) == 5
    times = owner_query(
        cloned_database,
        f"SELECT id::text FROM audit_events WHERE organization_id = '{organization_id}'"  # noqa: S608
        " ORDER BY occurred_at DESC, id DESC",
    )
    assert seen == [row[0] for row in times]


@pytest.mark.req("CASE-ORG-037")
def test_the_page_size_defaults_to_fifty_and_is_capped_at_one_hundred(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    owner_query(
        cloned_database,
        "INSERT INTO audit_events (id, occurred_at, actor_type, organization_id, action)"  # noqa: S608
        f" SELECT gen_random_uuid(), now() - n * interval '1 second', 'system', '{organization_id}',"
        " 'organization.renamed' FROM generate_series(1, 101) AS n",
    )
    sign_in(api, address)

    default = api.get(activity(organization_id)).json()
    capped = api.get(activity(organization_id), params={"limit": 100000}).json()

    assert (len(default["items"]), default["next_cursor"] is not None) == (50, True)
    assert (len(capped["items"]), capped["next_cursor"] is not None) == (100, True)


@pytest.mark.req("CASE-ORG-037")
def test_an_unreadable_cursor_is_an_invalid_parameter(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, address)

    response = api.get(activity(organization_id), params={"cursor": "garbage"})

    assert response.status_code == 422
    assert response.json()["errors"] == [
        {"location": ["query", "cursor"], "code": "invalid", "params": {}}
    ]


@pytest.mark.req("CASE-ORG-037")
def test_a_cursor_of_another_organization_is_refused(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    first = team_organization(cloned_database, [(owner_id, "owner")])
    second = team_organization(cloned_database, [(owner_id, "owner")])
    for minute in (1, 2, 3):
        add_event(cloned_database, first, minute)
    sign_in(api, address)
    cursor = api.get(activity(first), params={"limit": 1}).json()["next_cursor"]

    response = api.get(activity(second), params={"cursor": cursor})

    assert response.status_code == 422


@pytest.mark.req("CASE-ORG-036")
def test_an_event_past_its_retention_and_an_operators_identifier_are_not_shown(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    old, operator = new_id(), new_id()
    for event_id, recorded in ((old, "now() - interval '13 months'"), (operator, "now()")):
        owner_query(
            cloned_database,
            "INSERT INTO audit_events (id, occurred_at, actor_type, actor_id, organization_id,"  # noqa: S608
            f" action) VALUES ('{event_id}', {recorded}, 'operator', '{new_id()}',"
            f" '{organization_id}', 'organization.renamed')",
        )
    owner_query(
        cloned_database,
        f"UPDATE audit_events SET recorded_at = occurred_at WHERE id = '{old}'",  # noqa: S608
    )
    sign_in(api, address)

    items = api.get(activity(organization_id)).json()["items"]

    assert [item["id"] for item in items] == [operator]
    assert items[0]["actor_id"] is None
