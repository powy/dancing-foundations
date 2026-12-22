"""What an operator does to an account: find, block, unblock, revoke sessions, start deletion (ADR-0074).

Each service takes the operator context and the caller's session, takes its decisions before its
first write, and writes its audit event in the same transaction, so an action never succeeds
without its trace (ADR-0077, rule 16). A business outcome is returned, never raised (ADR-0091).
The statuses are the package's: `active`, `blocked` (by an operator only) and `being_deleted`.
Every service of the package refuses a status other than `active`, so a blocked account can
sign in nowhere, which is why blocking needs no other change.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from foundation_auth.account_deletion import (
    AccountBlocked,
    AccountNotActive,
    block_account_for_deletion,
)
from foundation_auth.emails import normalize_email
from foundation_auth.session_store import end_all_sessions
from foundation_auth.sign_in import Occasion
from foundation_auth.sign_up import ACTIVE
from foundation_auth.tables import accounts
from sqlalchemy import Row, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.core.operator import OperatorContext, mask_email
from app.core.request_id import current_request_id
from app.platform.accounts.deletion import DELETE_ACCOUNT, DeleteAccountArguments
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
from app.platform.organizations.api import (
    organizations_left_without_owner,
    revoke_invitations_sent_by,
)
from app.platform.tasks.api import enqueue

BLOCKED = "blocked"


@dataclass(frozen=True)
class AccountSummary:
    """An account as an operator sees it: the address is masked, never copied whole."""

    id: uuid.UUID
    status: str
    masked_email: str
    created_at: dt.datetime
    deleted_at: dt.datetime | None


@dataclass(frozen=True)
class Done:
    """The action was done; `count` is how many sessions it removed, when it removes some."""

    account_id: uuid.UUID
    count: int = 0


@dataclass(frozen=True)
class NoSuchAccount:
    """No account has this identifier."""


@dataclass(frozen=True)
class WrongStatus:
    """The account is not in the status the action needs; nothing was written."""

    status: str


@dataclass(frozen=True)
class OwnsTeamOrganizations:
    """The account is the only owner of organizations that have other members (C11)."""

    organization_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True)
class NoPublicUrl:
    """The confirmation email of a deletion needs `APP_PUBLIC_URL`, which is not set."""


Outcome = Done | NoSuchAccount | WrongStatus
DeletionOutcome = Done | NoSuchAccount | WrongStatus | OwnsTeamOrganizations | NoPublicUrl


def _summary(row: Row[Any]) -> AccountSummary:
    return AccountSummary(
        id=row.id,
        status=row.status,
        masked_email=mask_email(row.email),
        created_at=row.created_at,
        deleted_at=row.deleted_at,
    )


async def find_account_by_id(session: AsyncSession, account_id: uuid.UUID) -> AccountSummary | None:
    row = (await session.execute(select(accounts).where(accounts.c.id == account_id))).first()
    return None if row is None else _summary(row)


async def find_account_by_email(session: AsyncSession, address: str) -> AccountSummary | None:
    """The account with this address, once normalized as a sign-up does; `None` if there is none."""
    normalized = normalize_email(address)
    if normalized is None:
        return None
    row = (await session.execute(select(accounts).where(accounts.c.email == normalized))).first()
    return None if row is None else _summary(row)


async def _record(  # noqa: PLR0913 - one event: the action, who, whom, when and the link
    session: AsyncSession,
    action: AuditAction,
    context: OperatorContext,
    account_id: uuid.UUID,
    now: dt.datetime,
    operation_id: uuid.UUID | None = None,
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
) -> Done | NoSuchAccount | WrongStatus:
    """One conditional statement, so two operators at once change it once (ADR-0069)."""
    changed = await session.scalar(
        update(accounts)
        .where(accounts.c.id == account_id, accounts.c.status == from_status)
        .values(status=to_status, updated_at=now)
        .returning(accounts.c.id)
    )
    if changed is not None:
        return Done(account_id)
    current = await session.scalar(select(accounts.c.status).where(accounts.c.id == account_id))
    return NoSuchAccount() if current is None else WrongStatus(current)


async def block_account(
    session: AsyncSession, account_id: uuid.UUID, context: OperatorContext, now: dt.datetime
) -> Outcome:
    """Make an active account unusable at once: status `blocked`, its sessions deleted."""
    changed = await _change_status(
        session, account_id, from_status=ACTIVE, to_status=BLOCKED, now=now
    )
    if not isinstance(changed, Done):
        return changed
    removed = await end_all_sessions(session, account_id)
    await _record(session, OPS_ACCOUNT_BLOCKED, context, account_id, now)
    return Done(account_id, removed)


async def unblock_account(
    session: AsyncSession, account_id: uuid.UUID, context: OperatorContext, now: dt.datetime
) -> Outcome:
    """Give a blocked account its sign-in back; an account being deleted is never given back."""
    changed = await _change_status(
        session, account_id, from_status=BLOCKED, to_status=ACTIVE, now=now
    )
    if isinstance(changed, Done):
        await _record(session, OPS_ACCOUNT_UNBLOCKED, context, account_id, now)
    return changed


async def revoke_sessions(
    session: AsyncSession, account_id: uuid.UUID, context: OperatorContext, now: dt.datetime
) -> Outcome:
    """Delete every session of an account; it can sign in again, unlike a blocked one."""
    status = await session.scalar(select(accounts.c.status).where(accounts.c.id == account_id))
    if status is None:
        return NoSuchAccount()
    removed = await end_all_sessions(session, account_id)
    await _record(session, OPS_SESSIONS_REVOKED, context, account_id, now)
    return Done(account_id, removed)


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

    The decisions come first: an account that is not active (a blocked one is unblocked first,
    so a deliberate choice) or that is the only owner of a team with other members, and a missing
    public address for the confirmation email, are returned before anything is written.
    """
    if not public_url_is_set:
        return NoPublicUrl()
    status = await session.scalar(select(accounts.c.status).where(accounts.c.id == account_id))
    if status is None:
        return NoSuchAccount()
    if status != ACTIVE:
        return WrongStatus(status)
    blocking = await organizations_left_without_owner(session, account_id)
    if blocking:
        return OwnsTeamOrganizations(tuple(blocking))
    blocked = await block_account_for_deletion(
        session, account_id, Occasion(now, current_request_id.get())
    )
    if isinstance(blocked, AccountNotActive):
        return WrongStatus("not active")
    assert isinstance(blocked, AccountBlocked)  # noqa: S101 - narrows the union for mypy
    await revoke_invitations_sent_by(session, account_id, now)
    operation_id = new_identifier()
    await _record(session, OPS_ACCOUNT_DELETION_STARTED, context, account_id, now, operation_id)
    await enqueue(
        session,
        DELETE_ACCOUNT,
        DeleteAccountArguments(account_id=account_id, operation_id=operation_id, language=language),
        lock=str(account_id),
    )
    return Done(account_id)
