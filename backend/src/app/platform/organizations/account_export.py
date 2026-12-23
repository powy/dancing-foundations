"""What the data export reads of an account's organizations (C08).

The export holds the organizations the account belongs to, and, for each one the account is the
only member of, the data it holds: that data is the person's alone. An organization with other
members belongs to them too, and its owners export it (C08). Read only.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.organizations.models import Membership, Organization


@dataclass(frozen=True)
class ExportedMembership:
    """One membership of the account: the organization, the role held and whether it is shared."""

    organization_id: uuid.UUID
    name: str | None
    is_personal: bool
    role: str
    joined_at: dt.datetime
    # The account is the only member: the organization's data is exported with the account's.
    is_sole_member: bool


async def read_memberships_for_export(
    session: AsyncSession, account_id: uuid.UUID
) -> list[ExportedMembership]:
    """The account's memberships, oldest first, each with whether nobody else belongs to it."""
    members = (
        select(Membership.organization_id, func.count().label("member_count"))
        # Only the account's own organizations are counted, not every membership of the table.
        .where(
            Membership.organization_id.in_(
                select(Membership.organization_id).where(Membership.account_id == account_id)
            )
        )
        .group_by(Membership.organization_id)
        .subquery()
    )
    rows = await session.execute(
        select(
            Membership.organization_id,
            Organization.name,
            Organization.is_personal,
            Membership.role,
            Membership.created_at,
            members.c.member_count,
        )
        .join(Organization, Organization.id == Membership.organization_id)
        .join(members, members.c.organization_id == Membership.organization_id)
        .where(Membership.account_id == account_id)
        .order_by(Membership.created_at, Membership.organization_id)
    )
    return [
        ExportedMembership(
            organization_id=row.organization_id,
            name=row.name,
            is_personal=row.is_personal,
            role=row.role,
            joined_at=row.created_at,
            is_sole_member=row.member_count == 1,
        )
        for row in rows
    ]


async def read_personal_organization_id(
    session: AsyncSession, account_id: uuid.UUID
) -> uuid.UUID | None:
    """The account's personal organization, where its own files are filed, or `None`."""
    return await session.scalar(
        select(Organization.id).where(Organization.personal_account_id == account_id)
    )
