"""What an account's deletion does to the organizations it belongs to (C08, C11, ADR-0072).

Two parts. Before the account is blocked, `organizations_left_without_owner` finds the shared
organizations that would lose their only owner: the deletion is refused while there is one. The
cleanup, run by a task after the account is blocked, then takes the account out of each
organization in its own transaction (`end_membership_for_deletion`): its personal organization is
deleted, so is a team organization where it is the only member, and any other loses a member.
The organization's row is locked first, as every change of memberships does (ADR-0069).
"""

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.organizations.models import OWNER, Invitation, Membership, Organization
from app.platform.organizations.permissions import Role
from app.platform.organizations.service import (
    OrganizationCleanup,
    delete_organization,
    lock_organization,
)


async def organization_ids_of(session: AsyncSession, account_id: uuid.UUID) -> list[uuid.UUID]:
    """The organizations the account belongs to, in a fixed order (so locks are taken in one)."""
    rows = await session.scalars(
        select(Membership.organization_id)
        .where(Membership.account_id == account_id)
        .order_by(Membership.organization_id)
    )
    return list(rows)


async def organizations_left_without_owner(
    session: AsyncSession, account_id: uuid.UUID
) -> list[uuid.UUID]:
    """The team organizations that have other members and no other owner than this account.

    Each organization is locked before it is counted, in the order of its identifier, so the
    answer holds until the transaction ends (ADR-0069): a role change or a removal that would
    alter it waits. A personal organization is never one: it has no other member.
    """
    owned = await session.scalars(
        select(Membership.organization_id)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.account_id == account_id,
            Membership.role == OWNER,
            Organization.is_personal.is_(False),
        )
        .order_by(Membership.organization_id)
    )
    blocking: list[uuid.UUID] = []
    for organization_id in list(owned):
        if not await lock_organization(session, organization_id):
            continue
        counts = (
            await session.execute(
                select(
                    func.count().filter(Membership.role == OWNER),
                    func.count(),
                ).where(Membership.organization_id == organization_id)
            )
        ).one()
        owners, members = counts
        # The account is an owner (the query above), so one owner means it is the only one.
        if owners == 1 and members > 1:
            blocking.append(organization_id)
    return blocking


@dataclass(frozen=True)
class OrganizationDeletedWithAccount:
    """The organization held nobody else: it is deleted, with what it holds."""

    organization_id: uuid.UUID
    role: Role


@dataclass(frozen=True)
class MembershipEnded:
    """The account has no place in the organization any more; the others remain.

    `promoted` is the member who became owner because the account was the last one, if any: it
    only happens when somebody joined after the deletion was asked (a refusal is decided before).
    """

    organization_id: uuid.UUID
    role: Role
    promoted: uuid.UUID | None
    # The role the promoted member held before, for the audit event.
    promoted_role: Role | None


@dataclass(frozen=True)
class NothingToEnd:
    """The account is no longer a member (an earlier run did it), or the organization is gone."""


MembershipEndOutcome = OrganizationDeletedWithAccount | MembershipEnded | NothingToEnd


async def end_membership_for_deletion(
    session: AsyncSession,
    organization_id: uuid.UUID,
    account_id: uuid.UUID,
    cleanups: Sequence[OrganizationCleanup],
) -> MembershipEndOutcome:
    """Take the account out of one organization; idempotent, so a task can run it again.

    The organization is deleted when the account is its only member or it is the account's
    personal one. Otherwise the membership is deleted, after naming a new owner if the account was
    the last: the earliest member to have joined, who loses nothing the account had. Every
    decision is taken before the first write.
    """
    if not await lock_organization(session, organization_id):
        return NothingToEnd()
    members = (
        await session.execute(
            select(Membership.id, Membership.account_id, Membership.role)
            .where(Membership.organization_id == organization_id)
            .order_by(Membership.created_at, Membership.id)
        )
    ).all()
    mine = next((member for member in members if member.account_id == account_id), None)
    if mine is None:
        return NothingToEnd()
    role = Role(mine.role)
    kind = await session.scalar(
        select(Organization.personal_account_id).where(Organization.id == organization_id)
    )
    if kind == account_id or len(members) == 1:
        await delete_organization(session, organization_id, cleanups, personal=kind == account_id)
        return OrganizationDeletedWithAccount(organization_id, role)
    promoted: uuid.UUID | None = None
    promoted_role: Role | None = None
    others = [member for member in members if member.account_id != account_id]
    if role is Role.OWNER and not any(member.role == OWNER for member in others):
        successor = others[0]
        await session.execute(
            update(Membership).where(Membership.id == successor.id).values(role=OWNER)
        )
        promoted = successor.account_id
        promoted_role = Role(successor.role)
    await session.execute(delete(Membership).where(Membership.id == mine.id))
    return MembershipEnded(organization_id, role, promoted, promoted_role)


async def revoke_invitations_sent_by(
    session: AsyncSession, account_id: uuid.UUID, now: dt.datetime
) -> int:
    """Revoke the open invitations the account sent: one is valid only while its sender may invite.

    An accepted or revoked invitation keeps its history; `invited_by` stays valid, since the
    account's row stays. Returns how many were revoked.
    """
    revoked = await session.execute(
        update(Invitation)
        .where(
            Invitation.invited_by == account_id,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .values(revoked_at=now)
        .returning(Invitation.id)
    )
    return len(revoked.all())
