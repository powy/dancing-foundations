# ruff: noqa: S608  (the statements are built from identifiers the tests made themselves)
"""The attachments of an item on a real database and a real disk (ADR-0055, ADR-0059, ADR-0044).

What a client sees is in `conformance/items/attachments.test.ts`; these look at the rows and the
objects under the API.
"""

import asyncio
import uuid

import pytest
import test_file_transfers
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from test_audit_events import create_account, new_id, sign_in, team_organization
from test_file_consistency import add_file
from test_file_transfers import PNG, stored_keys, upload_in_api_mode
from test_items import add_item, items_of

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

# The fixtures of the upload tests: an API on a cloned database and a storage folder, and a member.
api = test_file_transfers.api
storage_folder = test_file_transfers.storage_folder
member = test_file_transfers.member


def attach(api: TestClient, organization_id: str, item_id: str, file_id: str) -> str:
    response = api.post(
        f"{items_of(organization_id)}/{item_id}/attachments", json={"file_id": file_id}
    )
    assert response.status_code == 201
    return str(response.json()["id"])


def state_of(database: ClonedDatabase, file_id: str) -> str | None:
    rows = owner_query(database, f"SELECT state FROM files WHERE id = '{file_id}'")
    return str(rows[0][0]) if rows else None


def links_of(database: ClonedDatabase, item_id: str) -> int:
    rows = owner_query(
        database, f"SELECT count(*) FROM item_attachments WHERE item_id = '{item_id}'"
    )
    return int(str(rows[0][0]))


def an_item(database: ClonedDatabase, organization_id: str) -> str:
    owner_rows = owner_query(
        database, f"SELECT account_id FROM memberships WHERE organization_id = '{organization_id}'"
    )
    return add_item(database, organization_id, str(owner_rows[0][0]))


@pytest.fixture
def owner(api: TestClient, cloned_database: ClonedDatabase) -> str:
    """A signed-in owner of a team organization (an item's deletion asks for one); its identifier."""
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "owner")])
    sign_in(api, address)
    return organization_id


@pytest.mark.req("CASE-FILES-012")
def test_detaching_and_deleting_the_item_mark_the_files_deleting_with_the_links(
    api: TestClient, cloned_database: ClonedDatabase, owner: str
) -> None:
    item = an_item(cloned_database, owner)
    first, _ = upload_in_api_mode(api, owner, PNG)
    second, _ = upload_in_api_mode(api, owner, PNG)
    detached = attach(api, owner, item, first)
    attach(api, owner, item, second)
    assert len(stored_keys(api.app.state.settings.storage_directory)) == 2  # type: ignore[attr-defined]

    removed = api.delete(f"{items_of(owner)}/{item}/attachments/{detached}")

    assert removed.status_code == 204
    assert (state_of(cloned_database, first), links_of(cloned_database, item)) == ("deleting", 1)
    assert state_of(cloned_database, second) == "ready"
    # The item's deletion takes the other one with it, in its own transaction.
    deleted = api.delete(f"{items_of(owner)}/{item}", headers={"If-Match": '"1"'})
    assert deleted.status_code == 204
    assert (state_of(cloned_database, second), links_of(cloned_database, item)) == ("deleting", 0)


@pytest.mark.req("CASE-FILES-013")
def test_the_database_refuses_a_foreign_file_and_a_second_link(
    api: TestClient, cloned_database: ClonedDatabase, member: str
) -> None:
    item = an_item(cloned_database, member)
    account_id, _ = create_account(cloned_database)
    other = team_organization(cloned_database, [(account_id, "owner")])
    foreign, _ = add_file(cloned_database, other, state="ready")
    own, _ = upload_in_api_mode(api, member, PNG)
    attach(api, member, item, own)

    def link(file_id: str) -> None:
        owner_query(
            cloned_database,
            "INSERT INTO item_attachments (id, organization_id, item_id, file_id, created_by) "
            f"VALUES ('{new_id()}', '{member}', '{item}', '{file_id}', '{account_id}')",
        )

    with pytest.raises(IntegrityError):
        link(foreign)
    with pytest.raises(IntegrityError):
        link(own)


@pytest.mark.req("CASE-FILES-013")
def test_an_organizations_cleanups_run_in_an_order_the_references_allow(
    api: TestClient, cloned_database: ClonedDatabase, owner: str
) -> None:
    item = an_item(cloned_database, owner)
    file_id, _ = upload_in_api_mode(api, owner, PNG)
    attach(api, owner, item, file_id)

    async def run_cleanups() -> None:
        async with business_session(cloned_database) as session, session.begin():
            for cleanup in api.app.state.organization_cleanups:  # type: ignore[attr-defined]
                await cleanup(session, uuid.UUID(owner))

    asyncio.run(run_cleanups())

    for table in ("item_attachments", "items", "files"):
        assert owner_query(
            cloned_database, f"SELECT count(*) FROM {table} WHERE organization_id = '{owner}'"
        ) == [(0,)]
