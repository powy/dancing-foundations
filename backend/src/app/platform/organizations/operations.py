"""What an operator reads of an organization: its members and its owners (ADR-0074).

Useful when nobody can reach an organization any more. It reads only; the addresses are masked.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from foundation_auth.tables import accounts
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.operator import mask_email
from app.platform.organizations.models import Membership, Organization

ROLE_ORDER = ("owner", "admin", "member")


@dataclass(frozen=True)
class MemberSummary:
    account_id: uuid.UUID
    role: str
    account_status: str
    masked_email: str
    since: dt.datetime


@dataclass(frozen=True)
class OrganizationSummary:
    id: uuid.UUID
    name: str | None
    is_personal: bool
    members: tuple[MemberSummary, ...]


async def organization_with_members(
    session: AsyncSession, organization_id: uuid.UUID
) -> OrganizationSummary | None:
    """The organization and its members, owners first; `None` when it does not exist."""
    organization = await session.get(Organization, organization_id)
    if organization is None:
        return None
    rows = await session.execute(
        select(Membership, accounts.c.status, accounts.c.email)
        .join(accounts, accounts.c.id == Membership.account_id)
        .where(Membership.organization_id == organization_id)
        .order_by(Membership.created_at, Membership.id)
    )
    members = tuple(
        sorted(
            (
                MemberSummary(
                    membership.account_id,
                    membership.role,
                    status,
                    mask_email(email),
                    membership.created_at,
                )
                for membership, status, email in rows
            ),
            key=lambda member: ROLE_ORDER.index(member.role),  # stable: oldest first in a role
        )
    )
    return OrganizationSummary(
        organization.id, organization.name, organization.is_personal, members
    )
