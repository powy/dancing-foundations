"""Keeping the rows and the objects consistent: the jobs of ADR-0059.

- `cleanup_stale_uploads`: a `pending` row that stayed so for the delay of the retention table
  becomes `deleting`. It races an upload on the same atomic move (see `service.expire_stale_pending`).
- `cleanup_unattached_files`: a `ready` file of a use with a link, that nothing linked within the
  delay of the retention table, becomes `deleting` too.
- `remove_marked_files`: for each `deleting` row, remove its objects, then the row. Storage is
  called with no transaction open (ADR-0009); deleting an absent object is not an error, so a run
  that stopped halfway is simply done again.
- `reconcile_storage`: count the objects no row names. It deletes nothing, ever: "no row" has
  innocent causes (a restored backup, a wrong bucket), so a person decides (ADR-0059).

Each function takes its session factory and storage, so a test drives it with a clock of its own.
"""

import datetime as dt
import logging
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.retention import (
    EXPORT_RETENTION,
    ORPHAN_OBJECT_GRACE,
    PENDING_UPLOAD_DELAY,
    UNATTACHED_FILE_DELAY,
)
from app.core.storage import FileStorage
from app.platform.files.models import DELETING, EXPORT, PENDING, READY
from app.platform.files.policies import UPLOAD_POLICIES
from app.platform.files.service import (
    MarkedFile,
    expire_ready_account_files,
    expire_stale_pending,
    expire_unattached,
    keys_with_rows,
    postpone_marked,
    read_marked,
    remove_marked_row,
)
from app.platform.files.transfers import policy_of_staging_key, staging_key_of

logger = logging.getLogger(__name__)

BATCH_SIZE = 500
# A run stops after this many batches, so it stays short and the next one goes on (ADR-0080).
MAX_BATCHES = 100


@dataclass(frozen=True)
class OrphanReport:
    """What the reconciliation saw: objects scanned, those no row names, and the age of the oldest.

    `too_recent` objects have no row either but are younger than the grace period, so they are
    not counted as orphans yet.
    """

    scanned: int
    orphans: int
    too_recent: int
    oldest_orphan_at: dt.datetime | None


async def cleanup_stale_uploads(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: dt.datetime,
    delay: dt.timedelta = PENDING_UPLOAD_DELAY,
) -> int:
    """Mark the uploads that stayed `pending` for `delay` as `deleting`, one short transaction per batch."""
    total = 0
    for _ in range(MAX_BATCHES):
        async with session_factory() as session, session.begin():
            marked = await expire_stale_pending(
                session, created_before=now - delay, now=now, limit=BATCH_SIZE
            )
        total += marked
        if marked < BATCH_SIZE:
            break
    return total


async def cleanup_unattached_files(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: dt.datetime,
    delay: dt.timedelta = UNATTACHED_FILE_DELAY,
) -> int:
    """Mark the `ready` files of a use with a link that nothing linked within `delay` as `deleting`.

    A use without a link (`UploadPolicy.link`) is left alone: nothing says what attaching it is.
    """
    total = 0
    for policy, definition in sorted(UPLOAD_POLICIES.items()):
        if definition.link is None:
            continue
        link_table, link_column = definition.link.table, definition.link.column
        for _ in range(MAX_BATCHES):
            async with session_factory() as session, session.begin():
                marked = await expire_unattached(
                    session,
                    policy=policy,
                    link_table=link_table,
                    link_column=link_column,
                    ready_before=now - delay,
                    now=now,
                    limit=BATCH_SIZE,
                )
            total += marked
            if marked < BATCH_SIZE:
                break
    return total


async def expire_exports(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: dt.datetime,
    retention: dt.timedelta = EXPORT_RETENTION,
) -> int:
    """Mark the data exports made ready more than `retention` ago as `deleting`; return how many.

    The download refuses an expired export by its own check; this only reclaims the space.
    """
    total = 0
    for _ in range(MAX_BATCHES):
        async with session_factory() as session, session.begin():
            marked = await expire_ready_account_files(
                session, purpose=EXPORT, ready_before=now - retention, now=now, limit=BATCH_SIZE
            )
        total += marked
        if marked < BATCH_SIZE:
            break
    return total


def keys_of(marked: MarkedFile) -> list[str]:
    """Every object a file may have: its final key and, when it was announced for a direct use, its staging key."""
    keys = [marked.storage_key]
    if marked.upload_policy is not None:
        keys.append(staging_key_of(marked.upload_policy, marked.storage_key))
    return keys


async def remove_marked_files(
    session_factory: async_sessionmaker[AsyncSession], storage: FileStorage, *, now: dt.datetime
) -> int:
    """Remove the objects of the `deleting` rows, then the rows; return how many rows went.

    A row whose object cannot be removed goes to the back of the queue, so it never blocks the
    others; the failure is raised once the batch is done, so the job is seen and retried.
    """
    removed = 0
    failure: Exception | None = None
    for _ in range(MAX_BATCHES):
        async with session_factory() as session, session.begin():
            batch = await read_marked(session, limit=BATCH_SIZE)
        for marked in batch:
            try:
                for key in keys_of(marked):
                    await storage.delete(key)
            except Exception as error:  # noqa: BLE001 - kept, raised after the other rows were done
                logger.warning("could not remove the objects of a deleted file", exc_info=True)
                failure = failure or error
                async with session_factory() as session, session.begin():
                    await postpone_marked(session, file_id=marked.id, now=now)
                continue
            try:
                async with session_factory() as session, session.begin():
                    removed += int(await remove_marked_row(session, file_id=marked.id))
            except IntegrityError as error:
                # Something still refers to the row (a feature's link): it must not stop the others.
                logger.warning("a deleted file is still referred to", exc_info=True)
                failure = failure or error
                async with session_factory() as session, session.begin():
                    await postpone_marked(session, file_id=marked.id, now=now)
        if len(batch) < BATCH_SIZE:
            break
    if failure is not None:
        raise failure
    return removed


def final_key_of(key: str) -> tuple[str, bool]:
    """The key a row would hold for this object, and whether the object is a staging one."""
    if policy_of_staging_key(key) is None:
        return key, False
    return key.split("/", 2)[2], True


async def reconcile_storage(
    session_factory: async_sessionmaker[AsyncSession],
    storage: FileStorage,
    *,
    now: dt.datetime,
    grace: dt.timedelta = ORPHAN_OBJECT_GRACE,
) -> OrphanReport:
    """List the objects and count those no row names; nothing is deleted.

    An object under `org/` or `account/` belongs to the row of that key, in any state. One under
    `staging/` belongs to a `pending` or `deleting` row only: a direct upload deletes its staging
    object when it publishes, so one beside a `ready` row is a late write nothing needs.
    """
    scanned = orphans = too_recent = 0
    oldest: dt.datetime | None = None
    batch: list[tuple[str, dt.datetime]] = []

    async def judge(objects: list[tuple[str, dt.datetime]]) -> None:
        nonlocal orphans, too_recent, oldest
        async with session_factory() as session, session.begin():
            finals = [final_key_of(key)[0] for key, _ in objects]
            anywhere = await keys_with_rows(session, finals, states=(PENDING, READY, DELETING))
            in_progress = await keys_with_rows(session, finals, states=(PENDING, DELETING))
        for key, modified_at in objects:
            final, is_staging = final_key_of(key)
            if final in (in_progress if is_staging else anywhere):
                continue
            if now - modified_at < grace:
                too_recent += 1
                continue
            if not await storage.exists(key):
                continue  # removed since it was listed
            orphans += 1
            oldest = modified_at if oldest is None else min(oldest, modified_at)

    async for stored in storage.list_prefix(""):
        scanned += 1
        batch.append((stored.key, stored.modified_at))
        if len(batch) >= BATCH_SIZE:
            await judge(batch)
            batch = []
    if batch:
        await judge(batch)
    return OrphanReport(scanned, orphans, too_recent, oldest)
