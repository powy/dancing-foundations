"""The attachments of an item: attach, list, find and detach (ADR-0055, C03).

The bytes are sent through the files module's two-step upload, under the policy `item_attachment`;
attaching links a `ready` file to an item. Every function takes the session of the caller's unit
of work and the organization it works in, and every query is scoped by it: an item or a file of
another organization is never found (ADR-0054). Permissions are the route's.

Detaching is one transaction: the link goes and the file is marked `deleting`, so the file is
gone for the application at once and a task removes its object afterward (ADR-0059).
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import and_, delete, func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.core.pagination import Position
from app.features.items.attachment_models import ItemAttachment
from app.features.items.models import Item
from app.features.items.service import delete_item
from app.platform.files.api import (
    ATTACHMENT,
    READY,
    File,
    mark_many_deleting,
    read_file,
    touch_ready_file,
)

ATTACHMENT_POLICY = "item_attachment"


@dataclass(frozen=True)
class StoredAttachment:
    """An attachment with what its file says of itself."""

    id: uuid.UUID
    file_id: uuid.UUID
    name: str
    size_bytes: int
    type: str
    created_at: dt.datetime


@dataclass(frozen=True)
class ItemNotFound:
    """No item of this organization has this identifier."""


@dataclass(frozen=True)
class FileNotAttachable:
    """The file is not a `ready` one of this organization sent for an attachment."""


@dataclass(frozen=True)
class AlreadyAttached:
    """The file is already attached, to this item or to another."""


@dataclass(frozen=True)
class AttachmentLimitReached:
    """The item already carries as many files as the settings allow."""


async def item_exists(
    session: AsyncSession, organization_id: uuid.UUID, item_id: uuid.UUID
) -> bool:
    """Whether the organization has this item."""
    found = await session.scalar(
        select(Item.id).where(Item.organization_id == organization_id, Item.id == item_id)
    )
    return found is not None


async def _lock_item(session: AsyncSession, organization_id: uuid.UUID, item_id: uuid.UUID) -> bool:
    """Lock the item's row to link a file to it or to delete it; `False` when absent.

    So two attachments count one after the other, and an attachment and the deletion of its item
    wait for each other instead of failing on the reference (ADR-0069).
    """
    found = await session.scalar(
        select(Item.id)
        .where(Item.organization_id == organization_id, Item.id == item_id)
        .with_for_update()
    )
    return found is not None


def _stored(attachment_id: uuid.UUID, created_at: dt.datetime, file: File) -> StoredAttachment:
    # A `ready` file has its size and type: the database says so (`ready_has_size_and_type`).
    assert file.size_bytes is not None and file.detected_type is not None  # noqa: S101
    return StoredAttachment(
        id=attachment_id,
        file_id=file.id,
        name=file.display_name,
        size_bytes=file.size_bytes,
        type=file.detected_type,
        created_at=created_at,
    )


async def attach(  # noqa: PLR0913 - what one attachment needs, each part given
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    item_id: uuid.UUID,
    file_id: uuid.UUID,
    account_id: uuid.UUID,
    now: dt.datetime,
    max_attachments: int,
) -> StoredAttachment | ItemNotFound | FileNotAttachable | AlreadyAttached | AttachmentLimitReached:
    """Link a `ready` file to an item that has fewer than `max_attachments` of them.

    The item's row is locked, so two attachments of one item count one after the other and the
    limit holds. The file is written once linked, so of this and the cleanup of the files never
    attached exactly one wins (ADR-0059, ADR-0069).
    """
    if not await _lock_item(session, organization_id, item_id):
        return ItemNotFound()
    stored = await read_file(session, file_id=file_id, organization_id=organization_id)
    if (
        stored is None
        or stored.state != READY
        or stored.purpose != ATTACHMENT
        or stored.upload_policy != ATTACHMENT_POLICY
    ):
        return FileNotAttachable()
    # Already attached is told before the limit: a retry of an attach that was done is a conflict.
    if await session.scalar(
        select(ItemAttachment.id).where(
            ItemAttachment.organization_id == organization_id, ItemAttachment.file_id == file_id
        )
    ):
        return AlreadyAttached()
    count = await session.scalar(
        select(func.count()).where(
            ItemAttachment.organization_id == organization_id, ItemAttachment.item_id == item_id
        )
    )
    if (count or 0) >= max_attachments:
        return AttachmentLimitReached()
    row = ItemAttachment(
        id=new_identifier(),
        organization_id=organization_id,
        item_id=item_id,
        file_id=file_id,
        created_by=account_id,
        created_at=now,
    )
    try:
        # A savepoint: the unique key decides a race between two attachments of one file. The
        # link comes first and the file's row is written after it, so a detachment waiting on
        # the same link never meets us holding the file (no deadlock); the write is what makes a
        # cleanup that read the file before this link re-read it and leave it alone.
        async with session.begin_nested():
            session.add(row)
            await session.flush()
            if not await touch_ready_file(
                session, file_id=file_id, organization_id=organization_id, now=now
            ):
                raise _FileGone
    except _FileGone:
        return FileNotAttachable()
    except IntegrityError as error:
        if _violated(error) == ATTACHED_ONCE:
            return AlreadyAttached()
        raise
    return _stored(row.id, now, stored)


class _FileGone(Exception):  # noqa: N818 - private control flow of `attach`
    """The file left `ready` while it was being attached."""


ATTACHED_ONCE = "uq_item_attachments_organization_id_file_id"


def _violated(error: IntegrityError) -> str | None:
    diagnostics = getattr(error.orig, "diag", None)
    return None if diagnostics is None else str(diagnostics.constraint_name)


def position_of(attachment: StoredAttachment) -> Position:
    """Where a page stops when this is its last attachment."""
    return Position(attachment.created_at, attachment.id)


async def list_attachments(  # noqa: PLR0913 - the item, and the page asked for
    session: AsyncSession,
    organization_id: uuid.UUID,
    item_id: uuid.UUID,
    after: Position | None,
    limit: int,
) -> list[StoredAttachment] | ItemNotFound:
    """Up to `limit` attachments of the item after `after`, whose file is `ready`, oldest first."""
    if not await item_exists(session, organization_id, item_id):
        return ItemNotFound()
    query = (
        select(ItemAttachment, File)
        .join(
            File,
            and_(
                File.id == ItemAttachment.file_id,
                File.organization_id == ItemAttachment.organization_id,
            ),
        )
        .where(
            ItemAttachment.organization_id == organization_id,
            ItemAttachment.item_id == item_id,
            File.state == READY,
        )
        .order_by(ItemAttachment.created_at, ItemAttachment.id)
        .limit(limit)
    )
    if after is not None:
        query = query.where(
            tuple_(ItemAttachment.created_at, ItemAttachment.id) > tuple_(after.at, after.id)
        )
    rows = (await session.execute(query)).all()
    return [_stored(row.id, row.created_at, file) for row, file in rows]


async def file_of_attachment(
    session: AsyncSession,
    organization_id: uuid.UUID,
    item_id: uuid.UUID,
    attachment_id: uuid.UUID,
) -> uuid.UUID | None:
    """The file of this attachment of this item, or `None` when there is none in this organization."""
    return await session.scalar(
        select(ItemAttachment.file_id).where(
            ItemAttachment.organization_id == organization_id,
            ItemAttachment.item_id == item_id,
            ItemAttachment.id == attachment_id,
        )
    )


async def detach(
    session: AsyncSession,
    organization_id: uuid.UUID,
    item_id: uuid.UUID,
    attachment_id: uuid.UUID,
    now: dt.datetime,
) -> bool:
    """Remove the link and mark its file `deleting`; `False` when the item has no such attachment."""
    file_id = await session.scalar(
        delete(ItemAttachment)
        .where(
            ItemAttachment.organization_id == organization_id,
            ItemAttachment.item_id == item_id,
            ItemAttachment.id == attachment_id,
        )
        .returning(ItemAttachment.file_id)
    )
    if file_id is None:
        return False
    await mark_many_deleting(session, file_ids=[file_id], organization_id=organization_id, now=now)
    return True


async def detach_all_of_item(
    session: AsyncSession, organization_id: uuid.UUID, item_id: uuid.UUID, now: dt.datetime
) -> None:
    """Remove every link of an item and mark the files `deleting`: the item's deletion calls it."""
    file_ids = (
        await session.scalars(
            delete(ItemAttachment)
            .where(
                ItemAttachment.organization_id == organization_id,
                ItemAttachment.item_id == item_id,
            )
            .returning(ItemAttachment.file_id)
        )
    ).all()
    if file_ids:
        await mark_many_deleting(
            session, file_ids=list(file_ids), organization_id=organization_id, now=now
        )


async def delete_attachments_of_organization(
    session: AsyncSession, organization_id: uuid.UUID
) -> None:
    """Delete every link of an organization, before its items and files go (C11)."""
    await session.execute(
        delete(ItemAttachment).where(ItemAttachment.organization_id == organization_id)
    )


async def delete_item_with_attachments(
    session: AsyncSession,
    organization_id: uuid.UUID,
    item_id: uuid.UUID,
    from_version: int,
    now: dt.datetime,
) -> bool:
    """Delete the item at `from_version` with its attachments, or change nothing and say `False`.

    The links go first, since they refer to the item. They are removed in a savepoint, undone when
    the version no longer matches: a refused deletion leaves the attachments where they were.
    """
    if not await _lock_item(session, organization_id, item_id):
        return False
    async with session.begin_nested() as savepoint:
        await detach_all_of_item(session, organization_id, item_id, now)
        deleted = await delete_item(session, organization_id, item_id, from_version)
        if not deleted:
            await savepoint.rollback()
    return deleted
