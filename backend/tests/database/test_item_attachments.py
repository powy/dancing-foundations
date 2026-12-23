# ruff: noqa: S608  (the statements are built from identifiers the tests made themselves)
"""The attachments of an item on a real database and a real disk (ADR-0055, ADR-0059, ADR-0044).

What a client sees is in `conformance/items/attachments.test.ts`; these look at the rows and the
objects under the API.
"""

import asyncio
import datetime as dt
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import test_file_transfers
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_audit_events import create_account, new_id, sign_in, team_organization
from test_file_consistency import LONG_AGO, add_file, factory_of
from test_file_transfers import PNG, stored_keys, upload_in_api_mode
from test_items import add_item, items_of

from app.core.clock import utc_now
from app.core.database import Base, create_session_factory
from app.core.storage import LocalFileStorage
from app.features.items import attachments
from app.features.items.attachments import delete_item_with_attachments
from app.platform.files.consistency import cleanup_unattached_files, remove_marked_files
from app.platform.files.policies import UPLOAD_POLICIES
from app.platform.files.service import expire_unattached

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


@pytest.mark.req("CASE-FILES-012")
def test_a_deletion_refused_for_its_version_leaves_the_links_and_the_files(
    api: TestClient, cloned_database: ClonedDatabase, owner: str
) -> None:
    item = an_item(cloned_database, owner)
    file_id, _ = upload_in_api_mode(api, owner, PNG)
    attach(api, owner, item, file_id)

    async def delete_at_stale_version() -> bool:
        async with business_session(cloned_database) as session, session.begin():
            return await delete_item_with_attachments(
                session, uuid.UUID(owner), uuid.UUID(item), 99, utc_now()
            )

    assert asyncio.run(delete_at_stale_version()) is False
    assert (state_of(cloned_database, file_id), links_of(cloned_database, item)) == ("ready", 1)


@pytest.mark.req("CASE-FILES-012")
def test_a_file_that_left_ready_cannot_be_attached_and_the_deletion_task_removes_the_object(
    api: TestClient, cloned_database: ClonedDatabase, owner: str, storage_folder: Path
) -> None:
    item = an_item(cloned_database, owner)
    other = an_item(cloned_database, owner)
    file_id, _ = upload_in_api_mode(api, owner, PNG)
    link = attach(api, owner, item, file_id)
    api.delete(f"{items_of(owner)}/{item}/attachments/{link}")

    again = api.post(f"{items_of(owner)}/{other}/attachments", json={"file_id": file_id})

    assert again.status_code == 422
    assert len(stored_keys(storage_folder)) == 1
    factory = create_session_factory(
        create_async_engine(cloned_database.application_url, poolclass=NullPool)
    )
    storage = LocalFileStorage(
        storage_folder, b"a-secret-for-the-tests-only", "http://x/s/", utc_now
    )
    assert asyncio.run(remove_marked_files(factory, storage, now=utc_now())) == 1
    assert stored_keys(storage_folder) == []
    assert state_of(cloned_database, file_id) is None


@pytest.mark.req("CASE-FILES-014")
def test_the_cleanup_marks_only_the_old_files_nothing_linked_and_the_task_removes_their_objects(
    api: TestClient, cloned_database: ClonedDatabase, owner: str, storage_folder: Path
) -> None:
    item = an_item(cloned_database, owner)
    policy = "item_attachment"
    forgotten, forgotten_key = add_file(
        cloned_database, owner, state="ready", created=LONG_AGO, policy=policy
    )
    linked, _ = add_file(cloned_database, owner, state="ready", created=LONG_AGO, policy=policy)
    unlinked_use, _ = add_file(cloned_database, owner, state="ready", created=LONG_AGO)
    young, _ = upload_in_api_mode(api, owner, PNG)
    account_id = owner_query(
        cloned_database, f"SELECT account_id FROM memberships WHERE organization_id = '{owner}'"
    )[0][0]
    owner_query(
        cloned_database,
        "INSERT INTO item_attachments (id, organization_id, item_id, file_id, created_by) "
        f"VALUES ('{new_id()}', '{owner}', '{item}', '{linked}', '{account_id}')",
    )
    factory = create_session_factory(
        create_async_engine(cloned_database.application_url, poolclass=NullPool)
    )

    marked = asyncio.run(cleanup_unattached_files(factory, now=utc_now()))
    again = asyncio.run(cleanup_unattached_files(factory, now=utc_now()))

    assert (marked, again) == (1, 0)
    assert state_of(cloned_database, forgotten) == "deleting"
    assert state_of(cloned_database, young) == "ready"
    assert state_of(cloned_database, linked) == "ready"
    assert state_of(cloned_database, unlinked_use) == "ready"
    storage = LocalFileStorage(
        storage_folder, b"a-secret-for-the-tests-only", "http://x/s/", utc_now
    )
    asyncio.run(storage.write(forgotten_key, _bytes_of(PNG)))
    assert len(stored_keys(storage_folder)) == 2
    assert asyncio.run(remove_marked_files(factory, storage, now=utc_now())) == 1
    assert state_of(cloned_database, forgotten) is None
    assert len(stored_keys(storage_folder)) == 1


def test_every_upload_policy_link_names_a_real_column() -> None:

    for policy in UPLOAD_POLICIES.values():
        if policy.link is not None:
            assert policy.link.column in Base.metadata.tables[policy.link.table].c


@pytest.mark.req("CASE-FILES-015")
def test_two_attachments_at_once_to_an_item_with_room_for_one_attach_exactly_one(
    api: TestClient, cloned_database: ClonedDatabase, owner: str
) -> None:
    item = an_item(cloned_database, owner)
    files = [upload_in_api_mode(api, owner, PNG + bytes([n]))[0] for n in range(2)]
    account_id = owner_query(
        cloned_database, f"SELECT account_id FROM memberships WHERE organization_id = '{owner}'"
    )[0][0]

    async def attach_file(file_id: str) -> object:
        async with business_session(cloned_database) as session, session.begin():
            return await attachments.attach(
                session,
                organization_id=uuid.UUID(owner),
                item_id=uuid.UUID(item),
                file_id=uuid.UUID(file_id),
                account_id=uuid.UUID(str(account_id)),
                now=utc_now(),
                max_attachments=1,
            )

    async def both() -> list[object]:
        return list(await asyncio.gather(*(attach_file(file_id) for file_id in files)))

    outcomes = asyncio.run(both())

    assert sorted(type(outcome).__name__ for outcome in outcomes) == [
        "AttachmentLimitReached",
        "StoredAttachment",
    ]
    assert links_of(cloned_database, item) == 1


@pytest.mark.req("CASE-FILES-014")
def test_attaching_a_file_written_long_ago_makes_its_last_write_recent(
    api: TestClient, cloned_database: ClonedDatabase, owner: str
) -> None:
    item = an_item(cloned_database, owner)
    file_id, _ = upload_in_api_mode(api, owner, PNG)
    owner_query(
        cloned_database,
        f"UPDATE files SET updated_at = now() - interval '2 days' WHERE id = '{file_id}'",
    )

    attach(api, owner, item, file_id)

    rows = owner_query(
        cloned_database,
        f"SELECT updated_at > now() - interval '1 hour' FROM files WHERE id = '{file_id}'",
    )
    assert rows[0][0] is True


def _race_setup(database: ClonedDatabase, organization: str) -> tuple[str, str, uuid.UUID]:
    """An item, an old unlinked `ready` file of the attachment use, and a member's identifier."""
    item = an_item(database, organization)
    file_id, _ = add_file(
        database, organization, state="ready", created=LONG_AGO, policy="item_attachment"
    )
    account_id = owner_query(
        database, f"SELECT account_id FROM memberships WHERE organization_id = '{organization}'"
    )[0][0]
    return item, file_id, uuid.UUID(str(account_id))


async def _attach_in_own_transaction(
    database: ClonedDatabase, organization: str, item: str, file_id: str, account_id: uuid.UUID
) -> object:
    async with business_session(database) as session, session.begin():
        return await attachments.attach(
            session,
            organization_id=uuid.UUID(organization),
            item_id=uuid.UUID(item),
            file_id=uuid.UUID(file_id),
            account_id=account_id,
            now=utc_now(),
            max_attachments=5,
        )


@pytest.mark.req("CASE-FILES-014")
def test_when_the_cleanup_holds_the_file_first_the_attachment_is_refused_and_links_nothing(
    cloned_database: ClonedDatabase, owner: str
) -> None:
    item, file_id, account_id = _race_setup(cloned_database, owner)

    async def run() -> object:
        async with business_session(cloned_database) as cleaning, cleaning.begin():
            marked = await expire_unattached(
                cleaning,
                policy="item_attachment",
                link_table="item_attachments",
                link_column="file_id",
                ready_before=utc_now(),
                now=utc_now(),
                limit=10,
            )
            assert marked == 1
            attaching = asyncio.create_task(
                _attach_in_own_transaction(cloned_database, owner, item, file_id, account_id)
            )
            await asyncio.sleep(1)  # it waits for the file's row, held by the cleanup
            assert not attaching.done()
        return await attaching

    assert isinstance(asyncio.run(run()), attachments.FileNotAttachable)
    assert links_of(cloned_database, item) == 0
    assert state_of(cloned_database, file_id) == "deleting"


@pytest.mark.req("CASE-FILES-014")
def test_when_the_attachment_holds_the_file_first_the_cleanup_leaves_it(
    cloned_database: ClonedDatabase, owner: str
) -> None:
    item, file_id, account_id = _race_setup(cloned_database, owner)
    factory = factory_of(cloned_database)
    later = utc_now() + dt.timedelta(days=3)

    async def run() -> tuple[int, int]:
        async with business_session(cloned_database) as attaching, attaching.begin():
            outcome = await attachments.attach(
                attaching,
                organization_id=uuid.UUID(owner),
                item_id=uuid.UUID(item),
                file_id=uuid.UUID(file_id),
                account_id=account_id,
                now=utc_now(),
                max_attachments=5,
            )
            assert isinstance(outcome, attachments.StoredAttachment)
            while_open = await cleanup_unattached_files(factory, now=later)
        return while_open, await cleanup_unattached_files(factory, now=later)

    assert asyncio.run(run()) == (0, 0)
    assert state_of(cloned_database, file_id) == "ready"
    assert links_of(cloned_database, item) == 1


async def _bytes_of(content: bytes) -> AsyncIterator[bytes]:
    yield content
