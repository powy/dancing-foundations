"""The items of an organization: create, read, list, change and delete (C03, ADR-0044).

Every function takes the session of the caller's unit of work and the organization it works in,
and every query is scoped by that organization: an item of another one is never found, so the
route answers `404` and nothing says it exists (ADR-0054). Permissions are the route's, asked of
`can()` before it calls here.
"""

import datetime as dt
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.core.pagination import Position
from app.features.items.models import Item


@dataclass(frozen=True)
class StoredItem:
    """An item as stored."""

    id: uuid.UUID
    created_by: uuid.UUID
    title: str
    description: str | None
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


def _stored(row: Item) -> StoredItem:
    return StoredItem(
        id=row.id,
        created_by=row.created_by,
        title=row.title,
        description=row.description,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@dataclass(frozen=True)
class NewItem:
    """What creating an item needs, parsed by the caller."""

    organization_id: uuid.UUID
    created_by: uuid.UUID
    title: str
    description: str | None
    created_at: dt.datetime


async def create_item(session: AsyncSession, new: NewItem) -> StoredItem:
    """Write an item at version 1."""
    item = Item(
        id=new_identifier(),
        organization_id=new.organization_id,
        created_by=new.created_by,
        title=new.title,
        description=new.description,
        version=1,
        created_at=new.created_at,
        updated_at=new.created_at,
    )
    session.add(item)
    await session.flush()
    return _stored(item)


async def read_item(
    session: AsyncSession, organization_id: uuid.UUID, item_id: uuid.UUID
) -> StoredItem | None:
    """The item, or `None` when this organization has none with that identifier."""
    row = await session.scalar(
        select(Item).where(Item.organization_id == organization_id, Item.id == item_id)
    )
    return None if row is None else _stored(row)


class ItemSort(StrEnum):
    """The orderings of the list: newest first, oldest first, and by title then newest first."""

    # Each has its index (ADR-0061); the identifier always follows, in the direction of the last
    # criterion.

    NEWEST = "-created_at"
    OLDEST = "created_at"
    TITLE = "title,-created_at"


def position_of(item: StoredItem, sort: ItemSort) -> Position:
    """Where a page stops when `item` is its last: the sort values the order needs."""
    return Position(item.created_at, item.id, item.title if sort is ItemSort.TITLE else None)


def _order_by(sort: ItemSort) -> list[ColumnElement[Any]]:
    match sort:
        case ItemSort.NEWEST:
            return [Item.created_at.desc(), Item.id.desc()]
        case ItemSort.OLDEST:
            return [Item.created_at.asc(), Item.id.asc()]
        case ItemSort.TITLE:
            return [Item.title.asc(), Item.created_at.desc(), Item.id.desc()]


def _after(sort: ItemSort, after: Position) -> ColumnElement[bool]:
    """The rows that come after `after` in the order, written so the index serves them."""
    match sort:
        case ItemSort.NEWEST:
            return tuple_(Item.created_at, Item.id) < tuple_(after.at, after.id)
        case ItemSort.OLDEST:
            return tuple_(Item.created_at, Item.id) > tuple_(after.at, after.id)
        case ItemSort.TITLE:
            assert after.key is not None, "a cursor of the title order holds a title"  # noqa: S101
            title = after.key
            # The bound on the title alone is what the index can seek to; the rest is exact.
            return and_(
                Item.title >= title,
                or_(
                    Item.title > title,
                    and_(
                        Item.title == title,
                        tuple_(Item.created_at, Item.id) < tuple_(after.at, after.id),
                    ),
                ),
            )


async def list_items(
    session: AsyncSession,
    organization_id: uuid.UUID,
    sort: ItemSort,
    after: Position | None,
    limit: int,
) -> list[StoredItem]:
    """Up to `limit` items after `after` in the order of `sort`, the identifier breaking ties."""
    statement = (
        select(Item)
        .where(Item.organization_id == organization_id)
        .order_by(*_order_by(sort))
        .limit(limit)
    )
    if after is not None:
        statement = statement.where(_after(sort, after))
    return [_stored(row) for row in (await session.scalars(statement)).all()]


@dataclass(frozen=True)
class ItemEdit:
    """What an edit needs: the version it starts from, the fields it names and the instant."""

    from_version: int
    change: Mapping[str, Any]
    now: dt.datetime


async def update_item(
    session: AsyncSession, organization_id: uuid.UUID, item_id: uuid.UUID, edit: ItemEdit
) -> StoredItem | None:
    """Merge `change` into the item if, and only if, it is still at `edit.from_version`.

    `edit.change` holds only the fields that were sent (RFC 7396, ADR-0062): an absent field is
    not in the statement, so it keeps its value, and `None` clears an optional one. The version is
    part of the statement and the new one is computed by the database, so two changes made from
    the same version cannot both succeed (ADR-0067, ADR-0069). `None` when no row matched.
    """
    row = await session.scalar(
        update(Item)
        .where(
            Item.organization_id == organization_id,
            Item.id == item_id,
            Item.version == edit.from_version,
        )
        .values(**edit.change, version=Item.version + 1, updated_at=edit.now)
        .returning(Item)
        .execution_options(populate_existing=True)
    )
    return None if row is None else _stored(row)


async def delete_item(
    session: AsyncSession, organization_id: uuid.UUID, item_id: uuid.UUID, from_version: int
) -> bool:
    """Delete the item if it is still at `from_version`; `False` when no row matched."""
    deleted = await session.scalar(
        delete(Item)
        .where(
            Item.organization_id == organization_id,
            Item.id == item_id,
            Item.version == from_version,
        )
        .returning(Item.id)
    )
    return deleted is not None


async def delete_items_of_organization(session: AsyncSession, organization_id: uuid.UUID) -> None:
    """Delete every item of an organization: its cleanup when the organization is deleted (C11)."""
    await session.execute(delete(Item).where(Item.organization_id == organization_id))
