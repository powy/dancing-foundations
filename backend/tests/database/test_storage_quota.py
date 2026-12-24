# ruff: noqa: S608  (the statements are built from identifiers the tests made themselves)
"""The storage quota of an organization on a real database and a real disk (ADR-0055, ADR-0069).

What a client sees is in `conformance/files/files.test.ts`; these look at the rows, the objects and
the locks under the API.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
import test_file_transfers
from csrf_proof import CSRF_PROOF
from database_access import business_session, engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine
from test_audit_events import create_account, new_id, team_organization
from test_file_consistency import storage_in
from test_file_transfers import (
    announce,
    application_with,
    files_of,
    local_address,
    row_of,
    settings_for,
    stored_keys,
    upload_in_api_mode,
)

from app.core.clock import utc_now
from app.platform.files.policies import UPLOAD_POLICIES
from app.platform.files.quota import StorageLimits, StorageQuotaReached
from app.platform.files.transfers import (
    UploadInstructions,
    receive_content,
    start_upload,
)
from app.platform.organizations.api import OrganizationContext, find_organization_context

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

QUOTA = 1000
LIMITS = StorageLimits(max_bytes=QUOTA, max_pending_uploads=5)

storage_folder = test_file_transfers.storage_folder
member = test_file_transfers.member


def png(size: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n".ljust(size, b"\x00")


@pytest.fixture
def api(cloned_database: ClonedDatabase, storage_folder: Path) -> Iterator[TestClient]:
    settings = settings_for(cloned_database, storage_folder).model_copy(
        update={"storage_max_bytes_per_organization": QUOTA}
    )
    with TestClient(application_with(settings), headers=CSRF_PROOF) as client:
        yield client


def test_a_file_refused_at_its_publication_leaves_no_object_and_takes_no_room(
    api: TestClient, cloned_database: ClonedDatabase, member: str, storage_folder: Path
) -> None:
    kept, _ = upload_in_api_mode(api, member, png(600))
    started = announce(api, member, policy="item_attachment", size=10).json()

    sent = api.put(local_address(started["upload_url"]), content=png(401))

    assert sent.status_code == 409
    assert sent.json()["code"] == "storage_quota_reached"
    assert row_of(cloned_database, started["file_id"])[0] == "deleting"
    assert stored_keys(storage_folder) == [f"org/{member}/{kept}"]
    assert upload_in_api_mode(api, member, png(400))[1].status_code == 200


@pytest.mark.req("CASE-FILES-017")
def test_a_direct_upload_over_the_quota_is_refused_at_completion(
    api: TestClient, cloned_database: ClonedDatabase, member: str, storage_folder: Path
) -> None:
    started = announce(api, member, policy="direct", size=10).json()
    api.put(local_address(started["upload_url"]), content=png(QUOTA + 1))

    completed = api.post(f"{files_of(member)}/{started['file_id']}/complete")

    assert completed.status_code == 409
    assert completed.json()["code"] == "storage_quota_reached"
    assert row_of(cloned_database, started["file_id"])[0] == "deleting"
    assert stored_keys(storage_folder) == []


@pytest.mark.req("CASE-FILES-018")
def test_a_data_export_and_a_deleted_file_do_not_count(
    api: TestClient, cloned_database: ClonedDatabase, member: str
) -> None:
    account_id = owner_query(
        cloned_database, f"SELECT account_id FROM memberships WHERE organization_id = '{member}'"
    )[0][0]
    export = new_id()
    owner_query(
        cloned_database,
        "INSERT INTO files (id, organization_id, purpose, account_id, storage_key, display_name,"
        f" state, size_bytes, detected_type) VALUES ('{export}', '{member}', 'export',"
        f" '{account_id}', 'account/{account_id}/{export}', 'a.zip', 'ready', {QUOTA},"
        " 'application/zip')",
    )
    deleted, _ = upload_in_api_mode(api, member, png(QUOTA))
    assert announce(api, member, policy="item_attachment", size=1).status_code == 409
    owner_query(cloned_database, f"UPDATE files SET state = 'deleting' WHERE id = '{deleted}'")

    assert announce(api, member, policy="item_attachment", size=QUOTA).status_code == 201


async def _member_of_a_new_organization(database: ClonedDatabase) -> OrganizationContext:
    account_id, _ = create_account(database)
    organization = team_organization(database, [(account_id, "member")])
    async with business_session(database) as session:
        context = await find_organization_context(
            session, uuid.UUID(organization), uuid.UUID(account_id)
        )
    assert context is not None
    return context


async def _while_another_upload_fills_the_quota[Outcome](
    database: ClonedDatabase, organization_id: uuid.UUID, step: Callable[[], Awaitable[Outcome]]
) -> Outcome:
    """Run `step` beside a transaction that holds the organization as an upload does and fills its quota."""
    async with business_session(database) as other, other.begin():
        await other.execute(
            sa.text("SELECT id FROM organizations WHERE id = :id FOR NO KEY UPDATE"),
            {"id": organization_id},
        )
        running = asyncio.ensure_future(step())
        await asyncio.sleep(1)  # it waits for the organization, held by the other upload
        assert not running.done()
        file_id = uuid.uuid7()
        await other.execute(
            sa.text(
                "INSERT INTO files (id, organization_id, purpose, storage_key, display_name, state,"
                " size_bytes, detected_type) VALUES (:id, :organization_id, 'attachment', :key,"
                " 'a.png', 'ready', :size, 'image/png')"
            ),
            {
                "id": file_id,
                "organization_id": organization_id,
                "key": f"org/{organization_id}/{file_id}",
                "size": QUOTA,
            },
        )
    return await running


async def _start(
    engine: AsyncEngine, folder: Path, context: OrganizationContext, announced_size: int
) -> object:
    return await start_upload(
        engine,
        storage_in(folder),
        context,
        UPLOAD_POLICIES,
        policy_name="item_attachment",
        display_name="a.png",
        announced_size=announced_size,
        announced_type="image/png",
        limits=LIMITS,
        now=utc_now(),
        base_path="",
    )


@pytest.mark.req("CASE-FILES-016")
def test_an_announcement_waits_for_another_upload_and_counts_it(
    cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    async def run() -> object:
        engine = engine_for(cloned_database)
        try:
            context = await _member_of_a_new_organization(cloned_database)
            return await _while_another_upload_fills_the_quota(
                cloned_database,
                context.organization_id,
                lambda: _start(engine, storage_folder, context, 1),
            )
        finally:
            await engine.dispose()

    assert asyncio.run(run()) == StorageQuotaReached()


@pytest.mark.req("CASE-FILES-016")
def test_a_publication_waits_for_another_upload_and_counts_it(
    cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    async def body() -> AsyncIterator[bytes]:
        yield png(100)

    async def run() -> object:
        engine = engine_for(cloned_database)
        try:
            context = await _member_of_a_new_organization(cloned_database)
            started = await _start(engine, storage_folder, context, 100)
            assert isinstance(started, UploadInstructions)
            return await _while_another_upload_fills_the_quota(
                cloned_database,
                context.organization_id,
                lambda: receive_content(
                    engine,
                    storage_in(storage_folder),
                    context,
                    UPLOAD_POLICIES,
                    file_id=started.file_id,
                    chunks=body(),
                    limits=LIMITS,
                    now=utc_now(),
                ),
            )
        finally:
            await engine.dispose()

    assert asyncio.run(run()) == StorageQuotaReached()
    assert stored_keys(storage_folder) == []


def _states_of(database: ClonedDatabase) -> list[str]:
    return sorted(str(row[0]) for row in owner_query(database, "SELECT state FROM files"))


@pytest.mark.req("CASE-FILES-016")
def test_two_announcements_at_once_with_room_for_one_start_exactly_one(
    cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    async def run() -> list[object]:
        engine = engine_for(cloned_database)
        try:
            context = await _member_of_a_new_organization(cloned_database)
            return list(
                await asyncio.gather(
                    *(_start(engine, storage_folder, context, 600) for _ in range(2))
                )
            )
        finally:
            await engine.dispose()

    outcomes = asyncio.run(run())

    assert sorted(type(outcome).__name__ for outcome in outcomes) == [
        "StorageQuotaReached",
        "UploadInstructions",
    ]
    assert _states_of(cloned_database) == ["pending"]


@pytest.mark.req("CASE-FILES-016")
def test_two_uploads_at_once_that_pass_what_they_announced_publish_exactly_one(
    cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    async def body() -> AsyncIterator[bytes]:
        yield png(600)

    async def run() -> list[object]:
        engine = engine_for(cloned_database)
        try:
            context = await _member_of_a_new_organization(cloned_database)
            started = [await _start(engine, storage_folder, context, 10) for _ in range(2)]
            file_ids = [one.file_id for one in started if isinstance(one, UploadInstructions)]
            return list(
                await asyncio.gather(
                    *(
                        receive_content(
                            engine,
                            storage_in(storage_folder),
                            context,
                            UPLOAD_POLICIES,
                            file_id=file_id,
                            chunks=body(),
                            limits=LIMITS,
                            now=utc_now(),
                        )
                        for file_id in file_ids
                    )
                )
            )
        finally:
            await engine.dispose()

    outcomes = asyncio.run(run())

    assert sorted(type(outcome).__name__ for outcome in outcomes) == [
        "FileView",
        "StorageQuotaReached",
    ]
    assert _states_of(cloned_database) == ["deleting", "ready"]
    assert len(stored_keys(storage_folder)) == 1


@pytest.mark.req("CASE-FILES-016")
def test_an_upload_refused_at_its_publication_gives_its_room_to_the_one_that_waits(
    cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    async def body() -> AsyncIterator[bytes]:
        yield png(600)

    async def run() -> list[object]:
        engine = engine_for(cloned_database)
        try:
            context = await _member_of_a_new_organization(cloned_database)
            # The two announcements fill the quota; the first to publish counts the other's 500.
            started = [await _start(engine, storage_folder, context, 500) for _ in range(2)]
            async with business_session(cloned_database) as other, other.begin():
                await other.execute(
                    sa.text("SELECT id FROM organizations WHERE id = :id FOR NO KEY UPDATE"),
                    {"id": context.organization_id},
                )
                sending = [
                    asyncio.ensure_future(
                        receive_content(
                            engine,
                            storage_in(storage_folder),
                            context,
                            UPLOAD_POLICIES,
                            file_id=one.file_id,
                            chunks=body(),
                            limits=LIMITS,
                            now=utc_now(),
                        )
                    )
                    for one in started
                    if isinstance(one, UploadInstructions)
                ]
                await asyncio.sleep(1)  # both are stored and wait for the organization
                assert [task.done() for task in sending] == [False, False]
            return list(await asyncio.gather(*sending))
        finally:
            await engine.dispose()

    outcomes = asyncio.run(run())

    assert sorted(type(outcome).__name__ for outcome in outcomes) == [
        "FileView",
        "StorageQuotaReached",
    ]
    assert _states_of(cloned_database) == ["deleting", "ready"]
    assert len(stored_keys(storage_folder)) == 1
