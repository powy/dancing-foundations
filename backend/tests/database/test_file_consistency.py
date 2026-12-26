# ruff: noqa: S608  (the statements are built from identifiers the tests made themselves)
"""The rows and the objects kept consistent, on a real database and a real disk (ADR-0059).

The cleanup of stale uploads, the deletion of marked files and the reconciliation, each driven
with a clock of its own, and the race between a slow upload and the cleanup.
"""

import asyncio
import datetime as dt
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from database_access import business_session, engine_for, owner_query
from database_server import ClonedDatabase
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from test_audit_events import create_account, new_id, team_organization

from app.core.clock import utc_now
from app.core.database import create_session_factory
from app.core.storage import LocalFileStorage
from app.health_report import Check, check_orphan_objects
from app.platform.files.api import UPLOAD_POLICIES, delete_files_of_organization, storage_key_of
from app.platform.files.consistency import (
    OrphanReport,
    cleanup_stale_uploads,
    reconcile_storage,
    remove_marked_files,
)
from app.platform.files.deletion import remove_organization_objects
from app.platform.files.quota import StorageLimits
from app.platform.files.transfers import (
    FileView,
    UploadClosed,
    receive_content,
    staging_key_of,
)
from app.platform.organizations.api import find_organization_context

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

NOW = dt.datetime(2026, 12, 18, 12, 0, tzinfo=dt.UTC)  # the storage's clock for signed addresses
LONG_AGO = "now() - interval '2 days'"
PNG = b"\x89PNG\r\n\x1a\n" + b"image bytes " * 20


def storage_in(folder: Path) -> LocalFileStorage:
    return LocalFileStorage(
        folder, b"a-signing-secret-for-the-tests-only", "http://x/s/", lambda: NOW
    )


async def one(content: bytes) -> AsyncIterator[bytes]:
    yield content


def add_file(  # noqa: PLR0913 - the columns of one row, each optional
    database: ClonedDatabase,
    organization: str,
    *,
    state: str,
    created: str = "now()",
    started: str | None = None,
    policy: str | None = None,
) -> tuple[str, str]:
    identifier = uuid.uuid7()
    key = storage_key_of(identifier, uuid.UUID(organization), None)
    content = (
        (", size_bytes, detected_type" if state == "ready" else ""),
        (", 20, 'image/png'" if state == "ready" else ""),
    )
    owner_query(
        database,
        "INSERT INTO files (id, organization_id, purpose, storage_key, display_name, state, "
        f"created_at, updated_at, upload_started_at, upload_policy{content[0]}) VALUES ('{identifier}', "
        f"'{organization}', 'attachment', '{key}', 'a.png', '{state}', {created}, {created}, "
        f"{started or 'NULL'}, {'NULL' if policy is None else repr(policy)}{content[1]})",
    )
    return str(identifier), key


def state_of(database: ClonedDatabase, file_id: str) -> str | None:
    rows = owner_query(database, f"SELECT state FROM files WHERE id = '{file_id}'")
    return str(rows[0][0]) if rows else None


def organization_of(database: ClonedDatabase) -> str:
    account_id, _ = create_account(database)
    return team_organization(database, [(account_id, "member")])


def factory_of(database: ClonedDatabase) -> async_sessionmaker[AsyncSession]:
    """A session factory with no pool: each `asyncio.run` of a test owns its connections and leaves none."""
    return create_session_factory(create_async_engine(database.application_url, poolclass=NullPool))


@pytest.mark.req("CASE-FILES-008")
def test_the_cleanup_marks_the_stale_pending_rows_and_nothing_else(
    cloned_database: ClonedDatabase,
) -> None:
    organization = organization_of(cloned_database)
    stale, _ = add_file(cloned_database, organization, state="pending", created=LONG_AGO)
    fresh, _ = add_file(cloned_database, organization, state="pending")
    ready, _ = add_file(cloned_database, organization, state="ready", created=LONG_AGO)
    # Created long ago, but its content was claimed a minute ago: the upload is alive.
    claimed, _ = add_file(
        cloned_database, organization, state="pending", created=LONG_AGO, started="now()"
    )

    marked = asyncio.run(cleanup_stale_uploads(factory_of(cloned_database), now=utc_now()))

    assert marked == 1
    assert state_of(cloned_database, stale) == "deleting"
    assert state_of(cloned_database, fresh) == "pending"
    assert state_of(cloned_database, ready) == "ready"
    assert state_of(cloned_database, claimed) == "pending"


@pytest.mark.req("CASE-FILES-008")
def test_running_the_cleanup_again_marks_nothing_more(cloned_database: ClonedDatabase) -> None:
    organization = organization_of(cloned_database)
    add_file(cloned_database, organization, state="pending", created=LONG_AGO)

    first = asyncio.run(cleanup_stale_uploads(factory_of(cloned_database), now=utc_now()))
    second = asyncio.run(cleanup_stale_uploads(factory_of(cloned_database), now=utc_now()))

    assert (first, second) == (1, 0)


async def slow_upload_outcome(
    database: ClonedDatabase, folder: Path, *, cleanup_wins: bool
) -> tuple[FileView | UploadClosed | object, str, str]:
    """An API upload whose body is still arriving when the cleanup runs (or has run) on its row."""
    account_id, _ = create_account(database)
    organization = team_organization(database, [(account_id, "member")])
    file_id, key = add_file(
        database, organization, state="pending", created=LONG_AGO, policy="item_attachment"
    )
    engine = engine_for(database)
    storage = storage_in(folder)
    try:
        async with business_session(database) as session:
            context = await find_organization_context(
                session, uuid.UUID(organization), uuid.UUID(account_id)
            )
        assert context is not None

        async def body() -> AsyncIterator[bytes]:
            yield PNG[:30]
            # The upload is claimed and streaming: the cleanup runs now, a day and an hour later.
            if cleanup_wins:
                later = utc_now() + dt.timedelta(days=3)
                await cleanup_stale_uploads(create_session_factory(engine), now=later)
                # and its deletion task removes the row before the last bytes are written
                await remove_marked_files(create_session_factory(engine), storage, now=utc_now())
            yield PNG[30:]

        outcome = await receive_content(
            engine,
            storage,
            context,
            UPLOAD_POLICIES,
            file_id=uuid.UUID(file_id),
            chunks=body(),
            limits=StorageLimits(max_bytes=1_000_000, max_pending_uploads=10),
            now=utc_now(),
        )
        # The deletion task runs after the upload has written, as it may in production.
        await remove_marked_files(create_session_factory(engine), storage, now=utc_now())
        return outcome, file_id, key
    finally:
        await engine.dispose()


@pytest.mark.req("CASE-FILES-009")
def test_when_the_cleanup_wins_the_slow_upload_is_closed_and_leaves_no_object(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    outcome, file_id, key = asyncio.run(
        slow_upload_outcome(cloned_database, tmp_path, cleanup_wins=True)
    )

    assert isinstance(outcome, UploadClosed)
    assert state_of(cloned_database, file_id) is None
    assert not asyncio.run(storage_in(tmp_path).exists(key))


@pytest.mark.req("CASE-FILES-009")
def test_when_the_upload_wins_the_cleanup_leaves_the_file_ready(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    outcome, file_id, key = asyncio.run(
        slow_upload_outcome(cloned_database, tmp_path, cleanup_wins=False)
    )

    assert isinstance(outcome, FileView)
    assert state_of(cloned_database, file_id) == "ready"
    marked = asyncio.run(
        cleanup_stale_uploads(factory_of(cloned_database), now=utc_now() + dt.timedelta(days=9))
    )
    assert marked == 0
    assert asyncio.run(storage_in(tmp_path).exists(key))


@pytest.mark.req("CASE-FILES-010")
def test_the_deletion_removes_the_objects_then_the_rows_and_never_a_ready_file(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    organization = organization_of(cloned_database)
    storage = storage_in(tmp_path)
    marked, marked_key = add_file(cloned_database, organization, state="deleting")
    direct, direct_key = add_file(
        cloned_database, organization, state="deleting", policy="direct_use"
    )
    ready, ready_key = add_file(cloned_database, organization, state="ready")
    staging = staging_key_of("direct_use", direct_key)

    async def scenario() -> tuple[int, int]:
        for key in (marked_key, direct_key, staging, ready_key):
            await storage.write(key, one(b"x"))
        first = await remove_marked_files(factory_of(cloned_database), storage, now=utc_now())
        second = await remove_marked_files(factory_of(cloned_database), storage, now=utc_now())
        return first, second

    assert asyncio.run(scenario()) == (2, 0)

    assert state_of(cloned_database, marked) is None
    assert state_of(cloned_database, direct) is None
    assert state_of(cloned_database, ready) == "ready"
    assert not asyncio.run(storage.exists(marked_key))
    assert not asyncio.run(storage.exists(staging))
    assert asyncio.run(storage.exists(ready_key))


@pytest.mark.req("CASE-FILES-010")
def test_a_deleting_row_whose_object_is_already_gone_is_still_removed(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    organization = organization_of(cloned_database)
    gone, _ = add_file(cloned_database, organization, state="deleting")

    removed = asyncio.run(
        remove_marked_files(factory_of(cloned_database), storage_in(tmp_path), now=utc_now())
    )

    assert removed == 1
    assert state_of(cloned_database, gone) is None


@pytest.mark.req("CASE-FILES-011")
def test_the_reconciliation_counts_the_objects_no_row_names_and_deletes_nothing(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    organization = organization_of(cloned_database)
    _, ready_key = add_file(cloned_database, organization, state="ready")
    _, pending_key = add_file(cloned_database, organization, state="pending", policy="direct_use")
    _, ready_staging_owner = add_file(cloned_database, organization, state="ready")
    storage = storage_in(tmp_path)
    orphan = f"org/{new_id()}/{uuid.uuid7()}"
    old_keys = (
        ready_key,  # has a row
        staging_key_of("direct_use", pending_key),  # a direct upload in progress
        staging_key_of("direct_use", ready_staging_owner),  # a late write beside a ready row
        orphan,  # no row
        "check/left-over",  # no row
    )

    async def scenario() -> tuple[OrphanReport, list[str]]:
        for key in old_keys:
            await storage.write(key, one(b"x"))
            long_ago = (utc_now() - dt.timedelta(days=3)).timestamp()
            os.utime(tmp_path / key, (long_ago, long_ago))
        await storage.write(f"org/{new_id()}/{uuid.uuid7()}", one(b"y"))  # no row, but recent
        report = await reconcile_storage(factory_of(cloned_database), storage, now=utc_now())
        remaining = sorted([stored.key async for stored in storage.list_prefix("")])
        return report, remaining

    report, remaining = asyncio.run(scenario())

    assert (report.scanned, report.orphans, report.too_recent) == (6, 3, 1)
    assert report.oldest_orphan_at is not None
    assert len(remaining) == 6


class FailingFor(LocalFileStorage):
    """Cannot delete one key, as a locked object would be."""

    def __init__(self, folder: Path, stuck_key: str) -> None:
        super().__init__(folder, b"a-signing-secret-for-the-tests-only", "http://x/s/", lambda: NOW)
        self._stuck_key = stuck_key

    async def delete(self, key: str) -> None:
        if key == self._stuck_key:
            raise PermissionError("locked")
        await super().delete(key)


@pytest.mark.req("CASE-FILES-010")
def test_an_object_that_cannot_be_removed_does_not_block_the_other_files(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    organization = organization_of(cloned_database)
    stuck, stuck_key = add_file(cloned_database, organization, state="deleting")
    other, _ = add_file(cloned_database, organization, state="deleting")
    storage = FailingFor(tmp_path, stuck_key)

    with pytest.raises(PermissionError):
        asyncio.run(remove_marked_files(factory_of(cloned_database), storage, now=utc_now()))

    assert state_of(cloned_database, other) is None
    assert state_of(cloned_database, stuck) == "deleting"


@pytest.mark.req("CASE-FILES-010")
def test_deleting_an_organization_queues_the_removal_of_its_objects(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    organization = organization_of(cloned_database)
    other = organization_of(cloned_database)
    _, key = add_file(cloned_database, organization, state="ready")
    _, staging_owner = add_file(cloned_database, organization, state="pending")
    _, kept_key = add_file(cloned_database, other, state="ready")
    storage = storage_in(tmp_path)

    async def scenario() -> int:
        async with business_session(cloned_database) as session, session.begin():
            await delete_files_of_organization(session, uuid.UUID(organization))
        for stored in (key, staging_key_of("item_attachment", staging_owner), kept_key):
            await storage.write(stored, one(b"x"))
        return await remove_organization_objects(
            storage, uuid.UUID(organization), ["item_attachment"]
        )

    assert asyncio.run(scenario()) == 2
    assert owner_query(
        cloned_database,
        "SELECT count(*) FROM procrastinate_jobs WHERE task_name = 'platform.files.delete_organization_objects'",
    ) == [(1,)]
    assert owner_query(
        cloned_database, f"SELECT count(*) FROM files WHERE organization_id = '{organization}'"
    ) == [(0,)]
    assert asyncio.run(storage.exists(kept_key))
    assert not asyncio.run(storage.exists(key))


def test_the_health_report_carries_the_count_of_orphan_objects(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    organization = organization_of(cloned_database)
    _, ready_key = add_file(cloned_database, organization, state="ready")
    storage = storage_in(tmp_path)

    async def scenario() -> Check:
        old = (utc_now() - dt.timedelta(days=3)).timestamp()
        for key in (ready_key, f"org/{new_id()}/{uuid.uuid7()}"):
            await storage.write(key, one(b"x"))
            os.utime(tmp_path / key, (old, old))
        engine = create_async_engine(cloned_database.application_url, poolclass=NullPool)
        try:
            return await check_orphan_objects(engine, storage)
        finally:
            await engine.dispose()

    check = asyncio.run(scenario())

    assert (check.ok, check.value) == (True, 1)
