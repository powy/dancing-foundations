"""What the data export reads of an organization's items (C08, C03).

Read only: the items of one organization with the files attached to each, as plain values the
export writes into `data.json`. The files' own rows are read by the files capability.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.items.attachment_models import ItemAttachment
from app.features.items.models import Item


@dataclass(frozen=True)
class ExportedItem:
    id: uuid.UUID
    title: str
    description: str | None
    created_by: uuid.UUID
    created_at: dt.datetime
    updated_at: dt.datetime
    # The files attached, oldest first: each is a file of the organization.
    attachment_file_ids: tuple[uuid.UUID, ...]


async def read_items_for_export(
    session: AsyncSession, organization_id: uuid.UUID
) -> list[ExportedItem]:
    """Every item of the organization, oldest first, with its attached files' identifiers."""
    items = (
        await session.scalars(
            select(Item)
            .where(Item.organization_id == organization_id)
            .order_by(Item.created_at, Item.id)
        )
    ).all()
    links = await session.execute(
        select(ItemAttachment.item_id, ItemAttachment.file_id)
        .where(ItemAttachment.organization_id == organization_id)
        .order_by(ItemAttachment.created_at, ItemAttachment.id)
    )
    by_item: dict[uuid.UUID, list[uuid.UUID]] = {}
    for item_id, file_id in links:
        by_item.setdefault(item_id, []).append(file_id)
    return [
        ExportedItem(
            id=item.id,
            title=item.title,
            description=item.description,
            created_by=item.created_by,
            created_at=item.created_at,
            updated_at=item.updated_at,
            attachment_file_ids=tuple(by_item.get(item.id, ())),
        )
        for item in items
    ]
