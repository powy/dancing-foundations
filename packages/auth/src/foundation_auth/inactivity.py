"""The activity of an account and the three statements of an inactivity deletion (C08, ADR-0079).

`accounts.last_active_at` is the last sign-in, or the last use of a session, written at most once
a day. An account with none for `inactive_for` (2 years by default in the application's retention
registry) is warned by email; when `warned_for` (30 days) has passed since the warning and the
account still shows no activity, it is deleted as if its person had asked: `block_inactive_account`
blocks it, and the application's task finishes the deletion. Any activity empties the warning, so
a person who signs in cancels the deletion.

The delays are arguments: this module reads no setting. The services receive the session of the
caller's transaction and never commit. Each statement re-checks its own condition, so a person who
signs in between the selection and the write is never warned or blocked.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.account_deletion import (
    AccountBlocked,
    AccountNotActive,
    block_account_for_deletion,
)
from foundation_auth.sign_in import Occasion
from foundation_auth.sign_up import ACTIVE
from foundation_auth.tables import accounts


@dataclass(frozen=True)
class InactiveAccount:
    """An account the selection found: only its identifier."""

    account_id: uuid.UUID


async def accounts_to_warn(
    session: AsyncSession,
    now: dt.datetime,
    inactive_for: dt.timedelta,
    limit: int,
    after: uuid.UUID | None = None,
) -> list[InactiveAccount]:
    """The active accounts with no activity for `inactive_for` that were not warned, by identifier.

    `after` is the last identifier of the previous batch, so a run walks the whole selection.
    """
    rows = await session.scalars(
        select(accounts.c.id)
        .where(
            accounts.c.status == ACTIVE,
            accounts.c.deleted_at.is_(None),
            accounts.c.inactivity_warned_at.is_(None),
            accounts.c.last_active_at < now - inactive_for,
        )
        .where(_after(after))
        .order_by(accounts.c.id)
        .limit(limit)
    )
    return [InactiveAccount(account_id) for account_id in rows]


@dataclass(frozen=True)
class AccountToWarn:
    """The address to warn, as the account holds it; never logged."""

    account_id: uuid.UUID
    email: str

    def __repr__(self) -> str:
        return f"AccountToWarn(account_id={self.account_id!r}, email=<redacted>)"


async def mark_inactivity_warned(
    session: AsyncSession, account_id: uuid.UUID, now: dt.datetime, inactive_for: dt.timedelta
) -> AccountToWarn | None:
    """Record the warning by one conditional statement; `None` when the account is no longer due.

    The caller writes the email in the same transaction, so the warning is recorded exactly when
    its email is written, once.
    """
    row = (
        await session.execute(
            update(accounts)
            .where(
                accounts.c.id == account_id,
                accounts.c.status == ACTIVE,
                accounts.c.deleted_at.is_(None),
                accounts.c.inactivity_warned_at.is_(None),
                accounts.c.last_active_at < now - inactive_for,
            )
            .values(inactivity_warned_at=now)
            .returning(accounts.c.id, accounts.c.email)
        )
    ).first()
    if row is None:
        return None
    return AccountToWarn(account_id=row.id, email=row.email)


async def accounts_to_delete(
    session: AsyncSession,
    now: dt.datetime,
    warned_for: dt.timedelta,
    limit: int,
    after: uuid.UUID | None = None,
) -> list[InactiveAccount]:
    """The active accounts warned `warned_for` ago or more that showed no activity since, by identifier."""
    rows = await session.scalars(
        select(accounts.c.id)
        .where(
            accounts.c.status == ACTIVE,
            accounts.c.deleted_at.is_(None),
            accounts.c.inactivity_warned_at <= now - warned_for,
            accounts.c.last_active_at < accounts.c.inactivity_warned_at,
        )
        .where(_after(after))
        .order_by(accounts.c.id)
        .limit(limit)
    )
    return [InactiveAccount(account_id) for account_id in rows]


@dataclass(frozen=True)
class NotDueForDeletion:
    """The account showed activity, or was blocked, since the selection: nothing is done."""


BlockInactiveOutcome = AccountBlocked | NotDueForDeletion


async def block_inactive_account(
    session: AsyncSession,
    account_id: uuid.UUID,
    now: dt.datetime,
    warned_for: dt.timedelta,
    occasion: Occasion,
) -> BlockInactiveOutcome:
    """Block the account for its deletion when it is still due, else do nothing.

    The row is locked while its condition is read, so a sign-in that commits first empties the
    warning and this finds the account not due, and one that comes after finds it blocked.
    """
    due = await session.scalar(
        select(accounts.c.id)
        .where(
            accounts.c.id == account_id,
            accounts.c.status == ACTIVE,
            accounts.c.deleted_at.is_(None),
            accounts.c.inactivity_warned_at <= now - warned_for,
            accounts.c.last_active_at < accounts.c.inactivity_warned_at,
        )
        .with_for_update()
    )
    if due is None:
        return NotDueForDeletion()
    outcome = await block_account_for_deletion(session, account_id, occasion)
    if isinstance(outcome, AccountNotActive):
        return NotDueForDeletion()
    return outcome


def _after(after: uuid.UUID | None) -> ColumnElement[bool]:
    return true() if after is None else accounts.c.id > after


async def start_activity_measure(session: AsyncSession, now: dt.datetime, limit: int) -> int:
    """Give `now` as their last activity to the active accounts that have none recorded.

    The column was empty until sign-ins wrote it: an account that nothing ever measured starts
    its delay when this runs, so none is warned for a past that was never recorded. At most
    `limit` accounts per call; the number changed is returned, so the caller goes on until it is
    below `limit`. An account that signs in meanwhile keeps the date its sign-in wrote.
    """
    unmeasured = (
        select(accounts.c.id)
        .where(
            accounts.c.status == ACTIVE,
            accounts.c.deleted_at.is_(None),
            accounts.c.last_active_at.is_(None),
        )
        .order_by(accounts.c.id)
        .limit(limit)
    )
    result = await session.execute(
        update(accounts)
        .where(accounts.c.id.in_(unmeasured), accounts.c.last_active_at.is_(None))
        .values(last_active_at=now)
    )
    return int(result.rowcount)  # type: ignore[attr-defined]
