"""Creating an organization, reading it, changing its name and deleting it (C11, ADR-0044, ADR-0067).

Every function takes the session of the caller's unit of work and decides before it writes.
Creating makes the organization and its creator's membership as `owner` in one transaction, so an
organization never exists without an owner. A name change is one statement that checks the version
the caller read, so two changes from one version never overwrite each other (ADR-0067, ADR-0069).
"""

import datetime as dt
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.organizations.context import OrganizationContext
from app.platform.organizations.models import OWNER, Invitation, Membership, Organization
from app.platform.organizations.permissions import Role

# What a feature does to delete the rows it holds for an organization, on the caller's session.
OrganizationCleanup = Callable[[AsyncSession, uuid.UUID], Awaitable[None]]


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


@dataclass(frozen=True)
class OrganizationLimitReached:
    """The account already belongs to as many team organizations as the limit allows."""


async def lock_account_organizations(session: AsyncSession, account_id: uuid.UUID) -> None:
    """Serialize the creations of one account: lock its personal organization's row.

    Every account has one (C11), and nothing else takes it before another lock while creating, so
    two creations that would each pass the limit run one after the other, the second counting what
    the first wrote (ADR-0069). The lock is `FOR NO KEY UPDATE`: it does not block, nor wait for,
    the writes of items that hold the organization `FOR KEY SHARE`. Nothing happens for an account with none.
    """
    await session.scalar(
        select(Organization.id)
        .where(Organization.personal_account_id == account_id)
        .with_for_update(key_share=True)
    )


async def count_team_organizations(session: AsyncSession, account_id: uuid.UUID) -> int:
    """How many team organizations the account belongs to: the ones it made and the ones it joined."""
    counted = await session.scalar(
        select(func.count())
        .select_from(Membership)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(Membership.account_id == account_id, Organization.is_personal.is_(False))
    )
    return counted or 0


async def create_organization_within_limit(
    session: AsyncSession,
    account_id: uuid.UUID,
    name: str,
    created_at: dt.datetime,
    limit: int,
) -> StoredOrganization | OrganizationLimitReached:
    """Create an organization unless the account is at its limit; decides before it writes."""
    await lock_account_organizations(session, account_id)
    if await count_team_organizations(session, account_id) >= limit:
        return OrganizationLimitReached()
    return await create_organization(session, account_id, name, created_at)


async def member_count(session: AsyncSession, organization_id: uuid.UUID) -> int:
    """How many members the organization has; exact under the organization's lock."""
    counted = await session.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.organization_id == organization_id)
    )
    return counted or 0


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


async def lock_organization(session: AsyncSession, organization_id: uuid.UUID) -> bool:
    """Lock the organization's row until the transaction ends; `False` when there is none.

    Every operation that can take an owner away takes this lock first, before the caller's
    membership lock, and then checks the rule again (ADR-0069, rule 3): requests that change one
    organization's memberships run one after the other, so each sees the state the last one left.
    """
    found = await session.scalar(
        select(Organization.id).where(Organization.id == organization_id).with_for_update()
    )
    return found is not None


@dataclass(frozen=True)
class StoredMember:
    """A membership as stored: its identifier, the account it gives a place to and its role."""

    id: uuid.UUID
    account_id: uuid.UUID
    role: Role


@dataclass(frozen=True)
class MemberRoleChanged:
    """The role was written (or already was the one asked); this is the stored state."""

    member: StoredMember


@dataclass(frozen=True)
class LastOwnerRequired:
    """The change would leave the organization with no owner: nothing was written."""


async def lock_member(
    session: AsyncSession, organization_id: uuid.UUID, account_id: uuid.UUID
) -> StoredMember | None:
    """The membership of this account in this organization, locked, or `None`.

    The organization is part of the lookup, so a membership of another organization is never found.
    """
    row = (
        await session.execute(
            select(Membership.id, Membership.account_id, Membership.role)
            .where(
                Membership.organization_id == organization_id, Membership.account_id == account_id
            )
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        return None
    return StoredMember(row.id, row.account_id, Role(row.role))


async def change_member_role(
    session: AsyncSession, organization_id: uuid.UUID, member: StoredMember, new_role: Role
) -> MemberRoleChanged | LastOwnerRequired:
    """Give a member a new role, unless that takes the organization's last owner away (C11).

    The caller holds the organization's lock (`lock_organization`) and has asked `can()`: the
    count of owners below is then the true one, and no other change can run before this ends.
    """
    if member.role is new_role:
        return MemberRoleChanged(member)
    if member.role is Role.OWNER:
        owners = await session.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.organization_id == organization_id, Membership.role == OWNER)
        )
        if owners is None or owners <= 1:
            return LastOwnerRequired()
    await session.execute(
        update(Membership)
        .where(Membership.organization_id == organization_id, Membership.id == member.id)
        .values(role=new_role.value)
    )
    return MemberRoleChanged(StoredMember(member.id, member.account_id, new_role))


@dataclass(frozen=True)
class MemberRemoved:
    """The membership was deleted: the account has no place in the organization any more."""


async def remove_member(
    session: AsyncSession, organization_id: uuid.UUID, member: StoredMember
) -> MemberRemoved | LastOwnerRequired:
    """Delete a membership, unless it is the last owner's (C11): the same rule for leaving.

    The caller holds the organization's lock (`lock_organization`) and has asked `can()`, so the
    count of owners is the true one and no other change can run before this ends. Data the member
    made stays: it belongs to the organization (C11).
    """
    if member.role is Role.OWNER:
        owners = await session.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.organization_id == organization_id, Membership.role == OWNER)
        )
        if owners is None or owners <= 1:
            return LastOwnerRequired()
    await session.execute(
        delete(Membership).where(
            Membership.organization_id == organization_id, Membership.id == member.id
        )
    )
    return MemberRemoved()


async def lock_organization_and_role(
    session: AsyncSession, context: OrganizationContext
) -> Role | None:
    """Lock the organization's row, then the caller's membership: the role held now, or `None`.

    The lock order of ADR-0069 for a route that must not meet a removal holding the row and waiting
    for the caller's membership. `None` when the organization is gone or the caller left.
    """
    if not await lock_organization(session, context.organization_id):
        return None
    return await lock_role(session, context)


async def lock_role_for_write(session: AsyncSession, context: OrganizationContext) -> Role | None:
    """The role the caller holds now, for a route that writes rows owned by the organization.

    The organization's row is locked `FOR KEY SHARE` first, then the caller's membership `FOR
    SHARE` (ADR-0054, ADR-0069): a deletion or a removal, which hold the organization `FOR UPDATE`,
    finish before the write starts, so a write never meets a vanished organization (a foreign key
    failure) or a member who was just removed. Writers of one organization do not wait for each
    other. `None` when the organization is gone or the caller left.
    """
    found = await session.scalar(
        select(Organization.id)
        .where(Organization.id == context.organization_id)
        .with_for_update(read=True, key_share=True)
    )
    if found is None:
        return None
    return await lock_role(session, context)


async def lock_organization_for_count(session: AsyncSession, organization_id: uuid.UUID) -> None:
    """Serialize the writes that count what the organization already has before they add to it.

    Taken before `lock_role_for_write`, in the order of ADR-0069. The lock is `FOR NO KEY UPDATE`:
    two such writes run one after the other, the second counting what the first wrote, while the
    organization's other writers, which hold it `FOR KEY SHARE`, do not wait. Nothing happens for
    an organization that is gone: `lock_role_for_write` then finds none.
    """
    await session.scalar(
        select(Organization.id)
        .where(Organization.id == organization_id)
        .with_for_update(key_share=True)
    )


@dataclass(frozen=True)
class OrganizationDeleted:
    """The organization, its memberships and its invitations are gone."""


async def delete_organization(
    session: AsyncSession,
    organization_id: uuid.UUID,
    cleanups: Sequence[OrganizationCleanup],
    *,
    personal: bool = False,
) -> OrganizationDeleted:
    """Delete a team organization with everything that belongs to it (C11).

    The caller holds the organization's lock (`lock_organization`), has asked `can()` and has
    refused a personal organization, which goes with its account: only the deletion of the
    account passes `personal=True`, and then only a personal organization is deleted. Each table is deleted in turn,
    the organization last, since the others refer to it (ADR-0044): the database cascades nothing.
    The features' tables are deleted first, by the `cleanups` the application hands over (a
    platform module never imports a feature): each deletes what its feature holds for the
    organization, on the same session.
    """
    for cleanup in cleanups:
        await cleanup(session, organization_id)
    await session.execute(delete(Invitation).where(Invitation.organization_id == organization_id))
    await session.execute(delete(Membership).where(Membership.organization_id == organization_id))
    deleted = await session.scalar(
        delete(Organization)
        .where(Organization.id == organization_id, Organization.is_personal.is_(personal))
        .returning(Organization.id)
    )
    if deleted is None:
        # A bug of the caller, which must have refused a personal or missing organization: raise,
        # so the unit of work rolls the two deletions above back.
        message = "the organization to delete is personal or does not exist"
        raise LookupError(message)
    return OrganizationDeleted()
