"""Creating an organization, reading it, and changing its name (C11, ADR-0044, ADR-0067).

Every function takes the session of the caller's unit of work and decides before it writes.
Creating makes the organization and its creator's membership as `owner` in one transaction, so an
organization never exists without an owner. A name change is one statement that checks the version
the caller read, so two changes from one version never overwrite each other (ADR-0067, ADR-0069).
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.organizations.context import OrganizationContext
from app.platform.organizations.models import OWNER, Membership, Organization
from app.platform.organizations.permissions import Role


@dataclass(frozen=True)
class StoredOrganization:
    """An organization as stored: a personal one has no name, the interface writes it."""

    id: uuid.UUID
    name: str | None
    is_personal: bool
    version: int


@dataclass(frozen=True)
class OrganizationRenamed:
    """The name was written; this is the stored state after it."""

    organization: StoredOrganization


@dataclass(frozen=True)
class OrganizationVersionChanged:
    """The organization is no longer at the version the change started from: nothing was written."""


async def create_organization(
    session: AsyncSession, account_id: uuid.UUID, name: str, created_at: dt.datetime
) -> StoredOrganization:
    """Write an organization and its creator's membership as owner (C11).

    The caller owns the transaction and has parsed the name.
    """
    organization = Organization(
        id=new_identifier(),
        is_personal=False,
        personal_account_id=None,
        name=name,
        created_at=created_at,
        updated_at=created_at,
        version=1,
    )
    session.add(organization)
    # The organization first: the membership refers to it.
    await session.flush()
    session.add(
        Membership(
            id=new_identifier(),
            organization_id=organization.id,
            account_id=account_id,
            role=OWNER,
            created_at=created_at,
        )
    )
    await session.flush()
    return StoredOrganization(organization.id, name, is_personal=False, version=1)


async def read_organization(
    session: AsyncSession, organization_id: uuid.UUID
) -> StoredOrganization | None:
    """The organization, or `None` when no row has this identifier."""
    row = (
        await session.execute(
            select(
                Organization.id, Organization.name, Organization.is_personal, Organization.version
            ).where(Organization.id == organization_id)
        )
    ).one_or_none()
    if row is None:
        return None
    return StoredOrganization(row.id, row.name, row.is_personal, row.version)


async def lock_role(session: AsyncSession, context: OrganizationContext) -> Role | None:
    """The role the caller holds now, with a shared lock on the membership, or `None` if it left.

    The second check of ADR-0054, made in the transaction of the work: the membership cannot be
    removed or changed before this transaction ends. Permissions are asked again at the moment
    they matter (ADR-0047), with the role found here, not the one the request started with.
    """
    role = await session.scalar(
        select(Membership.role)
        .where(
            Membership.organization_id == context.organization_id,
            Membership.account_id == context.account_id,
        )
        .with_for_update(read=True)
    )
    return None if role is None else Role(role)


async def rename_organization(
    session: AsyncSession,
    organization_id: uuid.UUID,
    name: str,
    version: int,
    changed_at: dt.datetime,
) -> OrganizationRenamed | OrganizationVersionChanged:
    """Give a team organization a new name if it is still at `version`, in one statement."""
    row = (
        await session.execute(
            update(Organization)
            .where(
                Organization.id == organization_id,
                Organization.version == version,
                Organization.is_personal.is_(False),
            )
            .values(name=name, version=Organization.version + 1, updated_at=changed_at)
            .returning(Organization.version)
        )
    ).one_or_none()
    if row is None:
        return OrganizationVersionChanged()
    return OrganizationRenamed(StoredOrganization(organization_id, name, False, row.version))
