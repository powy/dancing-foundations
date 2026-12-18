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

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.files.models import ATTACHMENT, DELETING, PENDING, READY, File, storage_key_of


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
        state=PENDING,
    )
    session.add(stored)
    await session.flush()
    return stored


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
    found = await session.scalar(
        select(File).where(File.id == file_id, File.organization_id == organization_id)
    )
    return found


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
    """Delete the rows of every file of an organization: its cleanup when it is deleted (C11).

    The objects are not touched here (no storage call inside a transaction, ADR-0009): they are
    left for the reconciliation, which finds an object with no row (ADR-0059).
    """
    await session.execute(delete(File).where(File.organization_id == organization_id))
