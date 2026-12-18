"""Idempotency keys on a real database: the creation of an item sent again (ADR-0068, ADR-0079).

Each test works on its own copy of the migrated database, with the real roles. What a client sees
of a replay from outside is in `conformance/items/`; these need two accounts, a member removed in
between, requests that overlap, rows of another age and the rights of the database role.
"""

import asyncio
from collections.abc import Iterator

import httpx
import pytest
import sqlalchemy as sa
from csrf_proof import CSRF_PROOF
from database_access import business_session, engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from test_audit_events import build_api, create_account, new_id, sign_in, team_organization

from app.core.database import create_session_factory
from app.core.identifiers import new_random_identifier
from app.platform.idempotency.service import fingerprint_of
from app.platform.tasks.operations import purge_idempotency_keys_in_batches

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

KEY_HEADER = "Idempotency-Key"


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with build_api(cloned_database) as client:
        yield client


def items_of(organization_id: str) -> str:
    return f"/api/orgs/{organization_id}/items"


def new_key() -> str:
    return str(new_random_identifier())


def count(database: ClonedDatabase, table: str, where: str = "true") -> int:
    rows = owner_query(database, f"SELECT count(*) FROM {table} WHERE {where}")  # noqa: S608
    return int(str(rows[0][0]))


def keyed(key: str) -> dict[str, str]:
    return {KEY_HEADER: key}


@pytest.fixture
def owner(api: TestClient, cloned_database: ClonedDatabase) -> tuple[str, str, str]:
    """A signed-in owner of a team organization: the account, its address and the organization."""
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "owner")])
    sign_in(api, address)
    return account_id, address, organization_id


@pytest.mark.req("CASE-ITEMS-026")
def test_a_creation_sent_again_with_its_key_returns_the_first_response_and_creates_once(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    _, _, organization_id = owner
    key = new_key()
    body = {"title": "Chair", "description": "Oak"}

    first = api.post(items_of(organization_id), json=body, headers=keyed(key))
    again = api.post(items_of(organization_id), json=body, headers=keyed(key))

    assert first.status_code == again.status_code == 201
    assert again.json() == first.json()
    for name in ("location", "etag", "cache-control"):
        assert again.headers[name] == first.headers[name]
    assert count(cloned_database, "items") == 1
    assert count(cloned_database, "idempotency_keys", "state = 'complete'") == 1


@pytest.mark.req("CASE-ITEMS-026")
def test_a_creation_without_a_key_is_created_each_time(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    _, _, organization_id = owner

    api.post(items_of(organization_id), json={"title": "Chair"})
    api.post(items_of(organization_id), json={"title": "Chair"})

    assert count(cloned_database, "items") == 2
    assert count(cloned_database, "idempotency_keys") == 0


@pytest.mark.req("CASE-ITEMS-027")
def test_identical_requests_sent_at_once_with_one_key_create_one_item(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    _, _, organization_id = owner
    key = new_key()

    async def race() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies=api.cookies,
            headers=CSRF_PROOF,
        ) as client:
            return list(
                await asyncio.gather(
                    *(
                        client.post(
                            items_of(organization_id), json={"title": "Chair"}, headers=keyed(key)
                        )
                        for _ in range(6)
                    )
                )
            )

    answers = asyncio.run(race())

    assert [a.status_code for a in answers] == [201] * 6
    assert all(a.json() == answers[0].json() for a in answers)
    assert count(cloned_database, "items") == 1


@pytest.mark.req("CASE-ITEMS-028")
def test_a_key_sent_with_another_body_or_organization_never_gets_the_first_response(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    account_id, _, organization_id = owner
    other_organization = team_organization(cloned_database, [(account_id, "owner")])
    key = new_key()
    first = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))
    assert first.status_code == 201

    other_body = api.post(items_of(organization_id), json={"title": "Table"}, headers=keyed(key))
    other_route = api.post(
        items_of(other_organization), json={"title": "Chair"}, headers=keyed(key)
    )

    for refused in (other_body, other_route):
        assert refused.status_code == 422
        assert refused.json()["code"] == "idempotency_key_reused"
        assert first.json()["id"] not in refused.text
    assert count(cloned_database, "items") == 1


@pytest.mark.req("CASE-ITEMS-028")
def test_the_same_key_of_two_accounts_is_two_requests(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    _, _, organization_id = owner
    second_id, second_address = create_account(cloned_database)
    owner_query(
        cloned_database,
        "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"  # noqa: S608
        f" ('{new_id()}', '{organization_id}', '{second_id}', 'member')",
    )
    key = new_key()
    first = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))
    api.cookies.clear()
    sign_in(api, second_address)

    second = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))

    assert second.status_code == 201
    assert second.json()["id"] != first.json()["id"]
    assert count(cloned_database, "items") == 2


@pytest.mark.req("CASE-ITEMS-029")
def test_a_member_removed_since_the_first_request_cannot_replay_it(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    account_id, _, organization_id = owner
    key = new_key()
    first = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))
    assert first.status_code == 201
    other_owner, _ = create_account(cloned_database)
    owner_query(
        cloned_database,
        "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"  # noqa: S608
        f" ('{new_id()}', '{organization_id}', '{other_owner}', 'owner')",
    )
    owner_query(
        cloned_database,
        f"DELETE FROM memberships WHERE account_id = '{account_id}'",  # noqa: S608
    )

    replay = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))

    assert replay.status_code == 404
    assert first.json()["id"] not in replay.text


@pytest.mark.req("CASE-ITEMS-030")
def test_a_request_still_in_progress_is_a_conflict_the_client_retries(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    account_id, _, organization_id = owner
    key = new_key()
    fingerprint = fingerprint_of(
        "POST", items_of(organization_id), {"title": "Chair", "description": None}
    )
    owner_query(
        cloned_database,
        "INSERT INTO idempotency_keys (account_id, key, fingerprint, state, created_at) VALUES"  # noqa: S608
        f" ('{account_id}', '{key}', '{fingerprint}', 'in_progress', now() - interval '30 hours')",
    )

    answer = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))

    # Even past the window: a key in progress is never treated as expired.
    assert answer.status_code == 409
    assert answer.json()["code"] == "idempotency_key_in_progress"
    assert count(cloned_database, "items") == 0


@pytest.mark.req("CASE-ITEMS-031")
def test_a_key_past_its_window_counts_as_absent_whether_or_not_it_was_purged(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    _, _, organization_id = owner
    key = new_key()
    first = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))
    owner_query(
        cloned_database,
        "UPDATE idempotency_keys SET created_at = now() - interval '25 hours'",
    )

    again = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))

    assert again.status_code == 201
    assert again.json()["id"] != first.json()["id"]
    assert count(cloned_database, "items") == 2
    assert count(cloned_database, "idempotency_keys") == 1
    assert count(cloned_database, "idempotency_keys", "created_at > now() - interval '1 hour'") == 1


@pytest.mark.req("CASE-ITEMS-032")
def test_the_purge_removes_complete_keys_past_the_window_and_nothing_else(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    fingerprint = "0" * 64

    def row(age: str, state: str) -> str:
        complete = state == "complete"
        return (
            "INSERT INTO idempotency_keys (account_id, key, fingerprint, state, response_status,"  # noqa: S608
            " response_body, response_headers, created_at) VALUES"
            f" ('{account_id}', gen_random_uuid(), '{fingerprint}', '{state}',"
            f" {'201' if complete else 'NULL'}, {'$${}$$::jsonb' if complete else 'NULL'},"
            f" {'$${}$$::jsonb' if complete else 'NULL'}, now() - interval '{age}')"
        )

    for age, state in (
        ("25 hours", "complete"),
        ("25 hours", "complete"),
        ("23 hours", "complete"),
        ("1 minute", "complete"),
        ("40 hours", "in_progress"),
    ):
        owner_query(cloned_database, row(age, state))

    async def purge() -> int:
        engine = engine_for(cloned_database)
        try:
            return await purge_idempotency_keys_in_batches(create_session_factory(engine))
        finally:
            await engine.dispose()

    assert asyncio.run(purge()) == 2
    assert count(cloned_database, "idempotency_keys") == 3
    assert count(cloned_database, "idempotency_keys", "state = 'in_progress'") == 1
    assert asyncio.run(purge()) == 0


@pytest.mark.req("CASE-ITEMS-033")
def test_a_creation_that_fails_leaves_no_key_so_the_retry_runs_again(
    api: TestClient,
    cloned_database: ClonedDatabase,
    owner: tuple[str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, organization_id = owner
    key = new_key()

    async def failing(*_: object) -> None:
        message = "the write failed"
        raise RuntimeError(message)

    with monkeypatch.context() as patch:
        patch.setattr("app.features.items.router.create_item", failing)
        with pytest.raises(RuntimeError):
            api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))
    assert count(cloned_database, "idempotency_keys") == 0

    retried = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(key))

    assert retried.status_code == 201
    assert count(cloned_database, "items") == 1


@pytest.mark.req("CASE-ITEMS-034")
def test_only_a_stored_success_with_no_credential_is_kept(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str]
) -> None:
    _, _, organization_id = owner
    api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(new_key()))
    # A refused request leaves nothing: the key is claimed only once permission and body are fine.
    api.post(items_of(organization_id), json={"title": ""}, headers=keyed(new_key()))

    rows = owner_query(
        cloned_database,
        "SELECT response_status, (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(response_headers) k)"
        " FROM idempotency_keys",
    )

    assert rows == [(201, ["Cache-Control", "ETag", "Location"])]


@pytest.mark.req("CASE-ITEMS-035")
def test_the_database_refuses_a_row_whose_response_does_not_match_its_state(
    cloned_database: ClonedDatabase,
) -> None:
    account_id, _ = create_account(cloned_database)
    insert = (
        "INSERT INTO idempotency_keys (account_id, key, fingerprint, state, response_status)"  # noqa: S608
        f" VALUES ('{account_id}', gen_random_uuid(), '{'0' * 64}', '%s', %s)"
    )

    for state, status in (("complete", "NULL"), ("in_progress", "201"), ("other", "NULL")):
        with pytest.raises(sa.exc.IntegrityError):
            owner_query(cloned_database, insert % (state, status))
    with pytest.raises(sa.exc.IntegrityError):
        owner_query(
            cloned_database,
            f"INSERT INTO idempotency_keys (account_id, key, fingerprint, state) VALUES"  # noqa: S608
            f" ('{account_id}', gen_random_uuid(), 'short', 'in_progress')",
        )
    with pytest.raises(sa.exc.IntegrityError):
        owner_query(
            cloned_database,
            "INSERT INTO idempotency_keys (account_id, key, fingerprint, state) VALUES"  # noqa: S608
            f" ('{new_id()}', gen_random_uuid(), '{'0' * 64}', 'in_progress')",
        )


@pytest.mark.req("CASE-ITEMS-036")
def test_the_application_role_changes_only_the_columns_that_hold_a_response(
    cloned_database: ClonedDatabase,
) -> None:
    async def held(column: str) -> bool:
        async with business_session(cloned_database) as session:
            return bool(
                await session.scalar(
                    sa.text(
                        "SELECT has_column_privilege(current_user, 'idempotency_keys', :c, 'UPDATE')"
                    ),
                    {"c": column},
                )
            )

    async def table_rights() -> set[str]:
        async with business_session(cloned_database) as session:
            rights = {
                right: bool(
                    await session.scalar(
                        sa.text("SELECT has_table_privilege(current_user, 'idempotency_keys', :r)"),
                        {"r": right},
                    )
                )
                for right in ("SELECT", "INSERT", "DELETE", "TRUNCATE")
            }
        return {right for right, allowed in rights.items() if allowed}

    written = {"state", "response_status", "response_body", "response_headers"}
    columns = {"account_id", "key", "fingerprint", "created_at", *written}
    assert {c for c in columns if asyncio.run(held(c))} == written
    assert asyncio.run(table_rights()) == {"SELECT", "INSERT", "DELETE"}


@pytest.mark.req("CASE-ITEMS-037")
@pytest.mark.parametrize(
    "value", ["not-a-key", "", "{" + "0" * 8 + "-0000-0000-0000-" + "0" * 12 + "}"]
)
def test_a_key_that_is_not_a_uuid_is_refused_and_nothing_is_created(
    api: TestClient, cloned_database: ClonedDatabase, owner: tuple[str, str, str], value: str
) -> None:
    _, _, organization_id = owner

    refused = api.post(items_of(organization_id), json={"title": "Chair"}, headers=keyed(value))

    assert refused.status_code == 422
    assert refused.json()["code"] == "validation_failed"
    assert refused.json()["errors"][0]["location"] == ["header", "Idempotency-Key"]
    assert count(cloned_database, "items") == 0


@pytest.mark.req("CASE-ITEMS-028")
def test_the_fingerprint_differs_with_the_method_the_route_and_the_body_only() -> None:
    base = fingerprint_of("POST", "/api/orgs/a/items", {"title": "Chair", "n": 1})

    assert fingerprint_of("POST", "/api/orgs/a/items", {"n": 1, "title": "Chair"}) == base
    assert fingerprint_of("PUT", "/api/orgs/a/items", {"title": "Chair", "n": 1}) != base
    assert fingerprint_of("POST", "/api/orgs/b/items", {"title": "Chair", "n": 1}) != base
    assert fingerprint_of("POST", "/api/orgs/a/items", {"title": "Chair", "n": 2}) != base
