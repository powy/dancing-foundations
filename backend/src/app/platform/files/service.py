"""The states of a file and the moves between them (ADR-0059).

Each move is one atomic `UPDATE ... WHERE state = ...`, never read-then-write (ADR-0069): of two
callers racing for the same move, one wins and the other is told so. A move that does not apply
returns `FileNotInState`, with nothing written. The caller opens the transaction and does the
storage work outside it (ADR-0009). Every function takes the organization the file must belong
to, so a file of another organization is `FileNotInState` too (404 at the route).
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import column as sa_column
from sqlalchemy import delete, exists, func, select, update
from sqlalchemy import table as sa_table
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.files.deletion import (
    DELETE_ACCOUNT_OBJECTS,
    DELETE_ORGANIZATION_OBJECTS,
    DeleteAccountObjectsArguments,
    DeleteOrganizationObjectsArguments,
)
from app.platform.files.models import ATTACHMENT, DELETING, PENDING, READY, File, storage_key_of
from app.platform.files.quota import StorageUse
from app.platform.tasks.api import enqueue


@dataclass(frozen=True)
class FileNotInState:
    """No file of this organization is in the state the move starts from."""


async def create_pending(  # noqa: PLR0913 - the parts of one file, each needed
    session: AsyncSession,
    *,
    file_id: uuid.UUID,
    organization_id: uuid.UUID,
    purpose: str,
    account_id: uuid.UUID | None,
    display_name: str,
    upload_policy: str | None = None,
    announced_size_bytes: int | None = None,
) -> File:
    """Insert a `pending` row with the key the server makes; the content comes next, outside the transaction.

    An attachment has no account and any other purpose has one (a database check says so too).
    """
    if (purpose == ATTACHMENT) != (account_id is None):
        raise ValueError("an attachment has no account, an account file has one")
    stored = File(
        id=file_id,
        organization_id=organization_id,
        purpose=purpose,
        account_id=account_id,
        storage_key=storage_key_of(file_id, organization_id, account_id),
        display_name=display_name,
        upload_policy=upload_policy,
        announced_size_bytes=announced_size_bytes,
        state=PENDING,
    )
    session.add(stored)
    await session.flush()
    return stored


async def read_storage_use(
    session: AsyncSession, *, organization_id: uuid.UUID, except_file_id: uuid.UUID | None = None
) -> StorageUse:
    """What the organization's files use, one file left out when it is the one being decided on.

    A `pending` file counts for the size it announced. A data export does not count (it belongs to
    an account and expires), nor does a file marked `deleting`, which is on its way out (ADR-0055).
    Exact only under the organization's lock (`lock_organization_for_count`).
    """
    row = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(func.coalesce(File.size_bytes, File.announced_size_bytes, 0)), 0
                ).label("used_bytes"),
                func.count().filter(File.state == PENDING).label("pending_uploads"),
            ).where(
                File.organization_id == organization_id,
                File.purpose == ATTACHMENT,
                File.state.in_((PENDING, READY)),
                File.id.is_distinct_from(except_file_id),
            )
        )
    ).one()
    return StorageUse(used_bytes=int(row.used_bytes), pending_uploads=row.pending_uploads)


async def claim_upload(
    session: AsyncSession, *, file_id: uuid.UUID, organization_id: uuid.UUID, now: dt.datetime
) -> File | FileNotInState:
    """Give one request the right to write the content of a `pending` file; every other is refused.

    One atomic statement (ADR-0069): of two requests racing to receive or complete the same
    upload, one gets the file, with the policy it was announced under, and the other is told
    `FileNotInState`. A file that was claimed and never finished stays `pending` until the
    cleanup removes it; the person starts a new upload.
    """
    result = await session.execute(
        update(File)
        .where(
            File.id == file_id,
            File.organization_id == organization_id,
            File.purpose == ATTACHMENT,
            File.state == PENDING,
            File.upload_started_at.is_(None),
        )
        .values(upload_started_at=now, updated_at=now)
        .returning(File)
    )
    claimed = result.scalar_one_or_none()
    return FileNotInState() if claimed is None else claimed


async def abandon_upload(
    session: AsyncSession, *, file_id: uuid.UUID, organization_id: uuid.UUID, now: dt.datetime
) -> None | FileNotInState:
    """`pending` to `deleting`: an upload that was refused; a task removes what was stored."""
    return await _move(session, file_id, organization_id, PENDING, DELETING, now)


async def read_file(
    session: AsyncSession, *, file_id: uuid.UUID, organization_id: uuid.UUID
) -> File | None:
    """The file of this organization with this identifier, in any state, or `None`."""
    return await session.scalar(
        select(File).where(
            File.id == file_id,
            File.organization_id == organization_id,
            # An account file (a data export) is reached only through its account's routes.
            File.purpose == ATTACHMENT,
        )
    )


async def touch_ready_file(
    session: AsyncSession, *, file_id: uuid.UUID, organization_id: uuid.UUID, now: dt.datetime
) -> bool:
    """Write `updated_at` of a `ready` file; `False` when it is not `ready` any more.

    A feature calls it once it has linked the file: the cleanup of the files never attached
    counts from `updated_at`, and a row written meanwhile is read again by it, so a file whose
    link is committed is never marked `deleting`. One atomic statement (ADR-0069).
    """
    result = await session.execute(
        update(File)
        .where(File.id == file_id, File.organization_id == organization_id, File.state == READY)
        .values(updated_at=now)
        .returning(File.id)
    )
    return result.first() is not None


async def read_ready_files(
    session: AsyncSession, *, file_ids: list[uuid.UUID], organization_id: uuid.UUID
) -> dict[uuid.UUID, File]:
    """The `ready` files of this organization among `file_ids`, by identifier."""
    found = await session.scalars(
        select(File).where(
            File.id.in_(file_ids), File.organization_id == organization_id, File.state == READY
        )
    )
    return {stored.id: stored for stored in found}


async def mark_ready(  # noqa: PLR0913 - what storage reports of the object, each needed
    session: AsyncSession,
    *,
    file_id: uuid.UUID,
    organization_id: uuid.UUID,
    size_bytes: int,
    detected_type: str,
    content_hash: str | None,
    now: dt.datetime,
) -> None | FileNotInState:
    """`pending` to `ready`, with what storage reports of the object; the hash may come later."""
    return await _move(
        session,
        file_id,
        organization_id,
        PENDING,
        READY,
        now,
        size_bytes=size_bytes,
        detected_type=detected_type,
        content_hash=content_hash,
    )


async def mark_deleting(
    session: AsyncSession,
    *,
    file_id: uuid.UUID,
    organization_id: uuid.UUID,
    now: dt.datetime,
) -> None | FileNotInState:
    """`ready` to `deleting`: the file disappears for the application; a task removes the object."""
    return await _move(session, file_id, organization_id, READY, DELETING, now)


async def mark_many_deleting(
    session: AsyncSession,
    *,
    file_ids: list[uuid.UUID],
    organization_id: uuid.UUID,
    now: dt.datetime,
) -> None:
    """`ready` to `deleting` for each of `file_ids` that is still `ready`, in one statement."""
    await session.execute(
        update(File)
        .where(File.id.in_(file_ids), File.organization_id == organization_id, File.state == READY)
        .values(state=DELETING, updated_at=now)
    )


async def _move(  # noqa: PLR0913 - one move of the table, each part needed
    session: AsyncSession,
    file_id: uuid.UUID,
    organization_id: uuid.UUID,
    from_state: str,
    to_state: str,
    now: dt.datetime,
    **content: object,
) -> None | FileNotInState:
    result = await session.execute(
        update(File)
        .where(
            File.id == file_id,
            File.organization_id == organization_id,
            File.state == from_state,
        )
        .values(state=to_state, updated_at=now, **content)
        .returning(File.id)
    )
    if result.scalar_one_or_none() is None:
        return FileNotInState()
    return None


async def delete_files_of_organization(session: AsyncSession, organization_id: uuid.UUID) -> None:
    """Delete the rows of every file of an organization, and queue the removal of its objects (C11).

    The rows go in this transaction, so none is left to mark `deleting`: a job written in the same
    transaction holds the organization's identifier and removes everything stored under it
    (ADR-0059). No storage call is made here (ADR-0009).
    """
    await session.execute(delete(File).where(File.organization_id == organization_id))
    await enqueue(
        session,
        DELETE_ORGANIZATION_OBJECTS,
        DeleteOrganizationObjectsArguments(organization_id=organization_id),
    )


async def delete_files_of_account(session: AsyncSession, account_id: uuid.UUID) -> None:
    """Delete the rows of the account's own files, and queue the removal of their objects (C08).

    Their rows are filed in the account's personal organization, so deleting that organization
    already removes them; this removes any other, and queues the job that clears `account/{id}/`,
    where the objects live. One job at a time per account: a second request finds one pending.
    No storage call is made here (ADR-0009).
    """
    await session.execute(delete(File).where(File.account_id == account_id))
    await enqueue(
        session,
        DELETE_ACCOUNT_OBJECTS,
        DeleteAccountObjectsArguments(account_id=account_id),
        queueing_lock=str(account_id),
    )


@dataclass(frozen=True)
class MarkedFile:
    """What the deletion task needs of a `deleting` row: its keys, never the person's data."""

    id: uuid.UUID
    storage_key: str
    upload_policy: str | None


async def expire_stale_pending(
    session: AsyncSession, *, created_before: dt.datetime, now: dt.datetime, limit: int
) -> int:
    """`pending` to `deleting` for the uploads whose last sign of life (the claim of its content, else its creation) is before
    `created_before`; return how many.

    One atomic statement (ADR-0069), and the same move an upload makes to become `ready`, so of a
    slow upload and this cleanup exactly one wins: a row `ready` is not touched here, and a row
    moved here makes the upload's own move fail, which then removes what it wrote. Rows locked by
    another transaction are skipped; the next run takes them.
    """
    result = await session.execute(
        update(File)
        .where(
            File.id.in_(
                select(File.id)
                .where(
                    File.state == PENDING,
                    func.coalesce(File.upload_started_at, File.created_at) < created_before,
                )
                .order_by(File.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ),
            File.state == PENDING,
        )
        .values(state=DELETING, updated_at=now)
        .returning(File.id)
    )
    return len(result.all())


async def expire_unattached(  # noqa: PLR0913 - the use, its link and the age, each needed
    session: AsyncSession,
    *,
    policy: str,
    link_table: str,
    link_column: str,
    ready_before: dt.datetime,
    now: dt.datetime,
    limit: int,
) -> int:
    """`ready` to `deleting` for the files of `policy` that no row of the link table refers to and
    that have not been written since `ready_before` (they became `ready` then); return how many.

    One atomic statement (ADR-0069). A feature writes the file's row (`touch_ready_file`) when it
    links it, so of an attachment and this cleanup one wins: a row written after this statement
    read it is read again and left alone, and one moved here is no longer `ready` for the
    attachment, which refuses it. Rows locked by another transaction are skipped; the next run
    takes them.
    """
    link = sa_table(link_table, sa_column(link_column))
    result = await session.execute(
        update(File)
        .where(
            File.id.in_(
                select(File.id)
                .where(
                    File.state == READY,
                    File.purpose == ATTACHMENT,
                    File.upload_policy == policy,
                    File.updated_at < ready_before,
                    ~exists().where(link.c[link_column] == File.id),
                )
                .order_by(File.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ),
            File.state == READY,
        )
        .values(state=DELETING, updated_at=now)
        .returning(File.id)
    )
    return len(result.all())


async def read_marked(session: AsyncSession, *, limit: int) -> list[MarkedFile]:
    """The oldest `deleting` rows, which wait for their objects to be removed."""
    result = await session.execute(
        select(File.id, File.storage_key, File.upload_policy)
        .where(File.state == DELETING)
        .order_by(File.updated_at)
        .limit(limit)
    )
    return [MarkedFile(row.id, row.storage_key, row.upload_policy) for row in result]


async def remove_marked_row(session: AsyncSession, *, file_id: uuid.UUID) -> bool:
    """Delete the row of a `deleting` file once its object is gone; `False` when it is not one."""
    result = await session.execute(
        delete(File).where(File.id == file_id, File.state == DELETING).returning(File.id)
    )
    return result.scalar_one_or_none() is not None


async def keys_with_rows(
    session: AsyncSession, keys: list[str], *, states: tuple[str, ...]
) -> set[str]:
    """The keys among `keys` that a row of one of `states` names."""
    result = await session.scalars(
        select(File.storage_key).where(File.storage_key.in_(keys), File.state.in_(states))
    )
    return set(result)


async def postpone_marked(session: AsyncSession, *, file_id: uuid.UUID, now: dt.datetime) -> None:
    """Send a `deleting` row to the back of the queue, after a failure to remove its object."""
    await session.execute(
        update(File).where(File.id == file_id, File.state == DELETING).values(updated_at=now)
    )


async def read_latest_account_file(
    session: AsyncSession, *, account_id: uuid.UUID, purpose: str, states: tuple[str, ...]
) -> File | None:
    """The newest file of the account with this purpose in one of `states`, or `None`.

    Looked up by account, never by organization: an account file is the person's alone, whoever
    owns the organization it is filed in (ADR-0055).
    """
    return await session.scalar(
        select(File)
        .where(File.account_id == account_id, File.purpose == purpose, File.state.in_(states))
        .order_by(File.created_at.desc(), File.id)
        .limit(1)
    )


async def mark_account_files_deleting(
    session: AsyncSession, *, account_id: uuid.UUID, purpose: str, now: dt.datetime
) -> None:
    """`ready` to `deleting` for every file of the account with this purpose, in one statement."""
    await session.execute(
        update(File)
        .where(File.account_id == account_id, File.purpose == purpose, File.state == READY)
        .values(state=DELETING, updated_at=now)
    )


async def abandon_account_file(
    session: AsyncSession, *, file_id: uuid.UUID, account_id: uuid.UUID, now: dt.datetime
) -> uuid.UUID | None:
    """`pending` to `deleting` for this account's file; its organization, or `None` when it is not `pending`.

    A `ready` file is never given up this way: it was delivered, and only its expiry or a new
    request removes it.
    """
    result = await session.execute(
        update(File)
        .where(File.id == file_id, File.account_id == account_id, File.state == PENDING)
        .values(state=DELETING, updated_at=now)
        .returning(File.organization_id)
    )
    return result.scalar_one_or_none()


async def expire_ready_account_files(
    session: AsyncSession, *, purpose: str, ready_before: dt.datetime, now: dt.datetime, limit: int
) -> int:
    """`ready` to `deleting` for the files of this purpose made ready before `ready_before`; return how many.

    One atomic statement (ADR-0069). Expiry is checked when a file is read, whatever this does:
    it only lets the object be removed (ADR-0079).
    """
    result = await session.execute(
        update(File)
        .where(
            File.id.in_(
                select(File.id)
                .where(File.purpose == purpose, File.state == READY, File.updated_at < ready_before)
                .order_by(File.updated_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ),
            File.state == READY,
        )
        .values(state=DELETING, updated_at=now)
        .returning(File.id)
    )
    return len(result.all())
