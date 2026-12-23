"""Invitations to an organization: send, send again, revoke, read and accept (C11, ADR-0044).

Every function takes the session of the caller's unit of work and decides before it writes; the
refusals are returned as values (ADR-0091). The token of an invitation is shown once, in the
email, and only its hash is stored. An invitation is open until it is accepted or revoked, and an
open one past its time is expired: that is decided here, at each read, whatever a purge does
(ADR-0079). An unknown, expired, revoked, accepted or no longer valid invitation is one outcome,
`InvitationNotUsable`, so a caller learns nothing more about which it was.

The operations that change who may enter an organization take its row lock first, then the
other locks (ADR-0069): a removal or a demotion of the sender, and an acceptance, run one after
the other, so an invitation never outlives its sender's right to invite (C11, point 7). An
invitation is not usable either while its sender's account is not active, whoever closed it.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from foundation_auth.account_view import read_account_view
from foundation_auth.emails import normalize_email
from foundation_auth.sign_up import ACTIVE
from foundation_auth.tables import accounts
from foundation_auth.tokens import IssuedToken, hash_token, issue_token
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.organizations.models import Invitation, Membership, Organization
from app.platform.organizations.permissions import Action, Role, can

_OPEN = (Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None))


@dataclass(frozen=True)
class StoredInvitation:
    """An invitation as stored, without its token: it cannot be read back."""

    id: uuid.UUID
    organization_id: uuid.UUID
    email: str
    role: Role
    invited_by: uuid.UUID
    language: str
    created_at: dt.datetime
    expires_at: dt.datetime


@dataclass(frozen=True)
class InvitationSent:
    """The invitation was written; `token` goes into its email and nowhere else."""

    invitation: StoredInvitation
    token: IssuedToken


@dataclass(frozen=True)
class AlreadyInvited:
    """An open invitation for this address exists in the organization: nothing was written."""


@dataclass(frozen=True)
class InvitationNotUsable:
    """No invitation can be used for this: unknown, expired, revoked, accepted, or its sender may
    no longer invite or has an account that is not active. Nothing was written, and nothing says which."""


@dataclass(frozen=True)
class WrongAddress:
    """The account's address is not the one invited: nothing was written."""


@dataclass(frozen=True)
class AlreadyMember:
    """The account already belongs to the organization: nothing was written."""


@dataclass(frozen=True)
class InvitationAccepted:
    """The account is now a member, with the invitation's role."""

    invitation_id: uuid.UUID
    organization_id: uuid.UUID
    role: Role


@dataclass(frozen=True)
class InvitationSeen:
    """What a person holding the link may see before accepting."""

    organization_name: str
    email: str
    role: Role
    expires_at: dt.datetime


def _stored(row: Invitation) -> StoredInvitation:
    return StoredInvitation(
        id=row.id,
        organization_id=row.organization_id,
        email=row.email,
        role=Role(row.role),
        invited_by=row.invited_by,
        language=row.language,
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


async def send_invitation(  # noqa: PLR0913 - the parts of one invitation, each needed
    session: AsyncSession,
    organization_id: uuid.UUID,
    sender_id: uuid.UUID,
    email: str,
    role: Role,
    language: str,
    now: dt.datetime,
    lifetime: dt.timedelta,
) -> InvitationSent | AlreadyInvited:
    """Write an open invitation for `email`, unless the organization has one open for it.

    The caller holds the organization's lock, has asked `can()` and has refused a personal
    organization. An open invitation past its time no longer counts: it is revoked first, so the
    address can be invited again. Never commits.
    """
    await session.execute(
        update(Invitation)
        .where(
            Invitation.organization_id == organization_id,
            Invitation.email == email,
            *_OPEN,
            Invitation.expires_at <= now,
        )
        .values(revoked_at=now)
    )
    token = issue_token()
    invitation_id = new_identifier()
    inserted = await session.scalar(
        pg_insert(Invitation)
        .values(
            id=invitation_id,
            organization_id=organization_id,
            email=email,
            role=role.value,
            token_hash=token.token_hash,
            invited_by=sender_id,
            language=language,
            created_at=now,
            expires_at=now + lifetime,
        )
        .on_conflict_do_nothing(
            index_elements=["organization_id", "email"],
            index_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
        )
        .returning(Invitation.id)
    )
    if inserted is None:
        return AlreadyInvited()
    stored = StoredInvitation(
        invitation_id, organization_id, email, role, sender_id, language, now, now + lifetime
    )
    return InvitationSent(stored, token)


async def lock_open_invitation(
    session: AsyncSession, organization_id: uuid.UUID, invitation_id: uuid.UUID
) -> StoredInvitation | None:
    """The invitation, locked, if it is open in this organization (expired or not), else `None`."""
    row = await session.scalar(
        select(Invitation)
        .where(
            Invitation.organization_id == organization_id, Invitation.id == invitation_id, *_OPEN
        )
        .with_for_update()
    )
    return None if row is None else _stored(row)


async def resend_invitation(  # noqa: PLR0913 - the parts of one invitation, each needed
    session: AsyncSession,
    invitation: StoredInvitation,
    sender_id: uuid.UUID,
    now: dt.datetime,
    lifetime: dt.timedelta,
) -> InvitationSent:
    """Give a locked open invitation a new token and a new time, and a new sender.

    The old link stops working at once: only the new token's hash is stored. The sender becomes
    the person who sends it again, so the invitation holds while they may invite (C11).
    """
    token = issue_token()
    await session.execute(
        update(Invitation)
        .where(Invitation.id == invitation.id)
        .values(token_hash=token.token_hash, invited_by=sender_id, expires_at=now + lifetime)
    )
    return InvitationSent(
        StoredInvitation(
            invitation.id,
            invitation.organization_id,
            invitation.email,
            invitation.role,
            sender_id,
            invitation.language,
            invitation.created_at,
            now + lifetime,
        ),
        token,
    )


async def revoke_invitation(
    session: AsyncSession, invitation: StoredInvitation, now: dt.datetime
) -> None:
    """Close a locked open invitation: its link stops working."""
    await session.execute(
        update(Invitation).where(Invitation.id == invitation.id).values(revoked_at=now)
    )


async def organization_of_link(session: AsyncSession, token: str) -> uuid.UUID | None:
    """The organization a link points to, found without a lock, or `None` for no such token.

    Accepting first needs it to take the organization's lock; whether the invitation can still be
    used is decided later, under the lock.
    """
    token_hash = hash_token(token)
    if token_hash is None:
        return None
    return await session.scalar(
        select(Invitation.organization_id).where(Invitation.token_hash == token_hash)
    )


async def _usable_invitation(
    session: AsyncSession, token: str, now: dt.datetime, *, lock: bool
) -> tuple[Invitation, str] | None:
    """The open, unexpired invitation of `token` and its organization's name, if its sender's
    account is active and may still invite with this role; `None` otherwise (C11, point 7)."""
    token_hash = hash_token(token)
    if token_hash is None:
        return None
    statement = (
        select(Invitation, Organization.name)
        .join(Organization, Organization.id == Invitation.organization_id)
        .where(
            Invitation.token_hash == token_hash,
            *_OPEN,
            Invitation.expires_at > now,
            Organization.is_personal.is_(False),
        )
    )
    if lock:
        statement = statement.with_for_update(of=Invitation)
    row = (await session.execute(statement)).one_or_none()
    if row is None or row.name is None:
        return None
    invitation = row[0]
    sender_statement = (
        select(Membership.role)
        .join(accounts, accounts.c.id == Membership.account_id)
        .where(
            Membership.organization_id == invitation.organization_id,
            Membership.account_id == invitation.invited_by,
            accounts.c.status == ACTIVE,
        )
    )
    if lock:
        # A removal or a demotion of the sender waits for this transaction, or is seen by it.
        # The account is read without a lock: a block locks the account, then the invitations, so
        # locking them here in the other order could deadlock. The invitation's lock, already
        # held, is what puts a block and an acceptance one after the other.
        sender_statement = sender_statement.with_for_update(read=True, of=Membership)
    sender_role = await session.scalar(sender_statement)
    if sender_role is None or not can(
        sender_role, Action.INVITATION_MANAGE, target_role=invitation.role
    ):
        return None
    return invitation, row.name


async def read_invitation(
    session: AsyncSession, token: str, now: dt.datetime
) -> InvitationSeen | InvitationNotUsable:
    """What the link shows: the organization, the address and the role, while it can be used."""
    found = await _usable_invitation(session, token, now, lock=False)
    if found is None:
        return InvitationNotUsable()
    invitation, organization_name = found
    return InvitationSeen(
        organization_name, invitation.email, Role(invitation.role), invitation.expires_at
    )


async def accept_invitation(
    session: AsyncSession, token: str, account_id: uuid.UUID, now: dt.datetime
) -> InvitationAccepted | InvitationNotUsable | WrongAddress | AlreadyMember:
    """Make the signed-in account a member, once, if its address is the one invited (C11).

    The caller holds the organization's lock. Every check comes before the first write; the
    invitation's closing is one statement that checks it is still open, so two acceptances of one
    link never both pass. Another account's address, or an account already in the organization,
    leaves the invitation open.
    """
    found = await _usable_invitation(session, token, now, lock=True)
    if found is None:
        return InvitationNotUsable()
    invitation, _name = found
    account = await read_account_view(session, account_id)
    # An account's address is always verified (C02): an unverified one is never a match.
    address = (
        None if account is None or not account.email_verified else normalize_email(account.email)
    )
    if address is None or address != invitation.email:
        return WrongAddress()
    already = await session.scalar(
        select(Membership.id).where(
            Membership.organization_id == invitation.organization_id,
            Membership.account_id == account_id,
        )
    )
    if already is not None:
        return AlreadyMember()
    closed = await session.scalar(
        update(Invitation)
        .where(Invitation.id == invitation.id, *_OPEN, Invitation.expires_at > now)
        .values(accepted_at=now)
        .returning(Invitation.id)
    )
    if closed is None:
        return InvitationNotUsable()
    session.add(
        Membership(
            id=new_identifier(),
            organization_id=invitation.organization_id,
            account_id=account_id,
            role=invitation.role,
            created_at=now,
        )
    )
    await session.flush()
    return InvitationAccepted(invitation.id, invitation.organization_id, Role(invitation.role))
