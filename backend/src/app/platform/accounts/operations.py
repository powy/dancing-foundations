"""What an operator does to an account: find, block, unblock, revoke sessions, start deletion (ADR-0074).

Each service takes the operator context and the caller's session, takes its decisions before its
first write, and writes its audit event in the same transaction, so an action never succeeds
without its trace (ADR-0077, rule 16). A business outcome is returned, never raised (ADR-0091).
The statuses are the package's: `active`, `blocked` (by an operator only) and `being_deleted`.
Every service of the package refuses a status other than `active`, so a blocked account can
sign in nowhere. What the account left behind that others can use, the invitations it sent, is
revoked with the block (C11).
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any, assert_never

from foundation_auth.account_view import SignInMethodView, read_account_view
from foundation_auth.emails import normalize_email
from foundation_auth.session_store import end_all_sessions
from foundation_auth.sign_up import ACTIVE
from foundation_auth.tables import accounts, auth_tokens
from sqlalchemy import Row, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.core.operator import OperatorContext, mask_email
from app.platform.accounts.deletion import (
    DeletionBegun,
    DeletionNotActive,
    OwnsTeamOrganizations,
    begin_account_deletion,
)
from app.platform.audit.api import (
    OPS_ACCOUNT_BLOCKED,
    OPS_ACCOUNT_DELETION_STARTED,
    OPS_ACCOUNT_UNBLOCKED,
    OPS_SESSIONS_REVOKED,
    AuditAction,
    Target,
    operation_details,
    operator_actor,
    record_event,
)
from app.platform.organizations.api import revoke_invitations_sent_by

BLOCKED = "blocked"


@dataclass(frozen=True)
class AccountSummary:
    """An account as an operator sees it: the address is masked, never copied whole.

    `sign_in_methods` are those that can be used, as the account's own page lists them: a
    provider by its issuer, never by the subject (ADR-0070).
    """

    id: uuid.UUID
    status: str
    masked_email: str
    created_at: dt.datetime
    deleted_at: dt.datetime | None
    sign_in_methods: tuple[SignInMethodView, ...]


@dataclass(frozen=True)
class Done:
    """The action was done, as the operation `operation_id`.

    `invitations_revoked` counts the open invitations the account had sent, `None` for an action
    that does not report them.
    """

    account_id: uuid.UUID
    operation_id: uuid.UUID
    sessions_removed: int = 0
    invitations_revoked: int | None = None


@dataclass(frozen=True)
class NoSuchAccount:
    """No account has this identifier."""


@dataclass(frozen=True)
class WrongStatus:
    """The account is not in the status the action needs; nothing was written."""

    status: str


@dataclass(frozen=True)
class NoPublicUrl:
    """The confirmation email of a deletion needs `APP_PUBLIC_URL`, which is not set."""


@dataclass(frozen=True)
class StatusChanged:
    """The conditional update found the account in the status it needs and changed it."""


Outcome = Done | NoSuchAccount | WrongStatus
DeletionOutcome = Done | NoSuchAccount | WrongStatus | OwnsTeamOrganizations | NoPublicUrl


async def _read_summary(session: AsyncSession, row: Row[Any] | None) -> AccountSummary | None:
    if row is None:
        return None
    view = await read_account_view(session, row.id)
    if view is None:
        return None
    return AccountSummary(
        id=row.id,
        status=row.status,
        masked_email=mask_email(row.email),
        created_at=row.created_at,
        deleted_at=row.deleted_at,
        sign_in_methods=view.methods,
    )


async def find_account_by_id(session: AsyncSession, account_id: uuid.UUID) -> AccountSummary | None:
    row = (await session.execute(select(accounts).where(accounts.c.id == account_id))).first()
    return await _read_summary(session, row)


async def find_account_by_email(session: AsyncSession, address: str) -> AccountSummary | None:
    """The account with this address, once normalized as a sign-up does; `None` if there is none."""
    normalized = normalize_email(address)
    if normalized is None:
        return None
    row = (await session.execute(select(accounts).where(accounts.c.email == normalized))).first()
    return await _read_summary(session, row)


async def _record(  # noqa: PLR0913 - one event: the action, who, whom, when and the link
    session: AsyncSession,
    action: AuditAction,
    context: OperatorContext,
    account_id: uuid.UUID,
    now: dt.datetime,
    operation_id: uuid.UUID,
) -> None:
    await record_event(
        session,
        action,
        operator_actor(),
        None,
        Target("account", account_id),
        operation_details(context),
        now,
        operation_id,
    )


async def _change_status(
    session: AsyncSession,
    account_id: uuid.UUID,
    *,
    from_status: str,
    to_status: str,
    now: dt.datetime,
) -> StatusChanged | NoSuchAccount | WrongStatus:
    """One conditional statement, so two operators at once change it once (ADR-0069)."""
    changed = await session.scalar(
        update(accounts)
        .where(accounts.c.id == account_id, accounts.c.status == from_status)
        .values(status=to_status, updated_at=now)
        .returning(accounts.c.id)
    )
    if changed is not None:
        return StatusChanged()
    current = await session.scalar(select(accounts.c.status).where(accounts.c.id == account_id))
    return NoSuchAccount() if current is None else WrongStatus(current)


async def block_account(
    session: AsyncSession, account_id: uuid.UUID, context: OperatorContext, now: dt.datetime
) -> Outcome:
    """Make an active account unusable at once: status `blocked`, and nothing it held still works.

    Its sessions are deleted. The links go too (a sign-up, reset or email-change link that was asked for before), so
    unblocking later does not bring a link an attacker asked for back to life.
    So do the open invitations the account sent, in every organization: whoever held its session
    could have invited an address of their own (C11).
    """
    changed = await _change_status(
        session, account_id, from_status=ACTIVE, to_status=BLOCKED, now=now
    )
    if not isinstance(changed, StatusChanged):
        return changed
    removed = await end_all_sessions(session, account_id)
    await session.execute(delete(auth_tokens).where(auth_tokens.c.account_id == account_id))
    revoked = await revoke_invitations_sent_by(session, account_id, now)
    operation_id = new_identifier()
    await _record(session, OPS_ACCOUNT_BLOCKED, context, account_id, now, operation_id)
    return Done(account_id, operation_id, sessions_removed=removed, invitations_revoked=revoked)


async def unblock_account(
    session: AsyncSession, account_id: uuid.UUID, context: OperatorContext, now: dt.datetime
) -> Outcome:
    """Give a blocked account its sign-in back; an account being deleted is never given back.

    No invitation comes back with it: one still open (sent while the block was being written, or
    by an account blocked before a block revoked them) is revoked here.
    """
    changed = await _change_status(
        session, account_id, from_status=BLOCKED, to_status=ACTIVE, now=now
    )
    if not isinstance(changed, StatusChanged):
        return changed
    revoked = await revoke_invitations_sent_by(session, account_id, now)
    operation_id = new_identifier()
    await _record(session, OPS_ACCOUNT_UNBLOCKED, context, account_id, now, operation_id)
    return Done(account_id, operation_id, invitations_revoked=revoked)


async def revoke_sessions(
    session: AsyncSession, account_id: uuid.UUID, context: OperatorContext, now: dt.datetime
) -> Outcome:
    """Delete every session of an account; it can sign in again, unlike a blocked one."""
    status = await session.scalar(select(accounts.c.status).where(accounts.c.id == account_id))
    if status is None:
        return NoSuchAccount()
    removed = await end_all_sessions(session, account_id)
    operation_id = new_identifier()
    await _record(session, OPS_SESSIONS_REVOKED, context, account_id, now, operation_id)
    return Done(account_id, operation_id, sessions_removed=removed)


async def start_account_deletion(  # noqa: PLR0913 - the operation's own inputs
    session: AsyncSession,
    account_id: uuid.UUID,
    context: OperatorContext,
    now: dt.datetime,
    *,
    language: str,
    public_url_is_set: bool,
) -> DeletionOutcome:
    """Do what the account's own request does (C08): block it, queue the task that completes it.

    The decisions come first: a missing public address for the confirmation email, an account
    that is not active (a blocked one is unblocked first, a deliberate step) and one that is the
    only owner of a team with other members are returned before anything is written.
    """
    if not public_url_is_set:
        return NoPublicUrl()
    status = await session.scalar(select(accounts.c.status).where(accounts.c.id == account_id))
    if status is None:
        return NoSuchAccount()
    if status != ACTIVE:
        return WrongStatus(status)
    operation_id = new_identifier()
    begun = await begin_account_deletion(
        session, account_id, now, operation_id=operation_id, language=language
    )
    match begun:
        case OwnsTeamOrganizations():
            return begun
        case DeletionNotActive():
            return WrongStatus("being_deleted")
        case DeletionBegun():
            await _record(
                session, OPS_ACCOUNT_DELETION_STARTED, context, account_id, now, operation_id
            )
            return Done(account_id, operation_id)
        case unreachable:
            assert_never(unreachable)
