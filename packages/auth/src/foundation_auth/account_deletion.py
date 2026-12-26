"""Deleting an account, in the two steps the package owns (C08, ADR-0072).

The application orchestrates the deletion; the package owns the status of the account and the
deletion of its own data. `block_account_for_deletion` makes the account unusable at once: its
status becomes `being_deleted`, which every service of the package refuses (sign-in, a session's
reading, a reset or an email-change link, a provider's return), and its sessions and links are
deleted. The application then cleans up what it holds. `finalize_account_deletion` comes last: it
deletes the sign-in methods, their credentials, the sessions, the tokens and the factors, replaces
the address with a unique one that cannot receive mail, sets `deleted_at` and asks for the
confirmation email. The `accounts` row stays, so the references to it stay valid.

The services receive the session of the caller's transaction and never commit. A business outcome
the caller handles on purpose is returned, never raised (ADR-0091); finalizing is idempotent, so a
task that runs twice writes one confirmation.
"""

import uuid
from dataclasses import dataclass
from typing import Final, Protocol

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.sign_in import Occasion
from foundation_auth.sign_up import ACCOUNT_ACTOR, ACCOUNT_TARGET, ACTIVE
from foundation_auth.tables import (
    accounts,
    auth_events,
    auth_factors,
    auth_tokens,
    credentials,
    sessions,
    sign_in_methods,
)

BEING_DELETED: Final = "being_deleted"
DELETION_STARTED: Final = "auth.account_deletion_started"
DELETION_COMPLETED: Final = "auth.account_deleted"


def anonymized_address(account_id: uuid.UUID) -> str:
    """The address a deleted account keeps: unique, lowercase and never routable (`.invalid`)."""
    return f"deleted-{account_id}@invalid"


@dataclass(frozen=True)
class AccountDeletedEmail:
    """The confirmation that the account is deleted, to the address it had."""

    recipient: str
    language: str

    def __repr__(self) -> str:
        return f"AccountDeletedEmail(recipient=<redacted>, language={self.language!r})"


class DeletionEmailPort(Protocol):
    """What the application provides: write the email in the caller's transaction."""

    async def queue(self, session: AsyncSession, email: AccountDeletedEmail) -> None: ...


@dataclass(frozen=True)
class AccountBlocked:
    """The account is `being_deleted`: it can sign in nowhere and holds no session or link."""

    account_id: uuid.UUID


@dataclass(frozen=True)
class AccountNotActive:
    """The account is not `active`: it is already being deleted, deleted, or blocked."""


BlockOutcome = AccountBlocked | AccountNotActive


async def block_account_for_deletion(
    session: AsyncSession, account_id: uuid.UUID, occasion: Occasion
) -> BlockOutcome:
    """Make the account unusable: `being_deleted`, its sessions and links deleted, one log line.

    One conditional statement changes the status, so two requests for one account block it once;
    the loser finds it no longer `active`. Rows that only an active account could use go with
    it: the sessions (a provider's exchanges follow them) and the tokens.
    """
    blocked = await session.scalar(
        update(accounts)
        .where(accounts.c.id == account_id, accounts.c.status == ACTIVE)
        .values(status=BEING_DELETED, updated_at=occasion.now)
        .returning(accounts.c.id)
    )
    if blocked is None:
        return AccountNotActive()
    await session.execute(delete(sessions).where(sessions.c.account_id == account_id))
    await session.execute(delete(auth_tokens).where(auth_tokens.c.account_id == account_id))
    await _write_event(session, occasion, DELETION_STARTED, account_id)
    return AccountBlocked(account_id=account_id)


async def account_is_being_deleted(session: AsyncSession, account_id: uuid.UUID) -> bool:
    """Whether the account was blocked for its deletion (finished or not): the task's gate.

    Nothing is deleted for an account that is not: the status is read before the first step, so
    a job that reaches the wrong account never deletes an active person's data.
    """
    status = await session.scalar(select(accounts.c.status).where(accounts.c.id == account_id))
    return bool(status == BEING_DELETED)


async def account_deletion_is_unfinished(session: AsyncSession, account_id: uuid.UUID) -> bool:
    """Whether the account is blocked for its deletion and the deletion has not finished.

    The account's row stays locked until the caller's transaction ends, so what the caller then
    writes about an unfinished deletion waits for its end, and for another caller doing the same.
    """
    unfinished = await session.scalar(
        select(accounts.c.id)
        .where(
            accounts.c.id == account_id,
            accounts.c.status == BEING_DELETED,
            accounts.c.deleted_at.is_(None),
        )
        .with_for_update()
    )
    return unfinished is not None


@dataclass(frozen=True)
class AccountDeleted:
    """The package's data of the account is deleted and its address anonymized."""

    account_id: uuid.UUID


@dataclass(frozen=True)
class AccountAlreadyDeleted:
    """Nothing to do: an earlier run finished (the confirmation was written by that run)."""


@dataclass(frozen=True)
class AccountNotBeingDeleted:
    """The account is `active` or blocked: it was never asked to be deleted, so nothing is done."""


FinalizeOutcome = AccountDeleted | AccountAlreadyDeleted | AccountNotBeingDeleted


async def finalize_account_deletion(
    session: AsyncSession,
    port: DeletionEmailPort,
    account_id: uuid.UUID,
    language: str,
    occasion: Occasion,
) -> FinalizeOutcome:
    """Delete the package's data of an account that is `being_deleted`, and anonymize its row.

    The account's row is locked, so two runs go one after the other and the second finds it done.
    The address is read before it is replaced, and the confirmation is written in the same
    transaction: both happen or neither does. The caller has deleted what the application holds.
    """
    row = (
        await session.execute(
            select(accounts.c.status, accounts.c.email, accounts.c.deleted_at)
            .where(accounts.c.id == account_id)
            .with_for_update()
        )
    ).first()
    if row is None:
        return AccountNotBeingDeleted()
    if row.deleted_at is not None:
        return AccountAlreadyDeleted()
    if row.status != BEING_DELETED:
        return AccountNotBeingDeleted()
    address: str = row.email
    methods = select(sign_in_methods.c.id).where(sign_in_methods.c.account_id == account_id)
    await session.execute(delete(credentials).where(credentials.c.sign_in_method_id.in_(methods)))
    await session.execute(delete(sign_in_methods).where(sign_in_methods.c.account_id == account_id))
    await session.execute(delete(sessions).where(sessions.c.account_id == account_id))
    await session.execute(delete(auth_tokens).where(auth_tokens.c.account_id == account_id))
    await session.execute(delete(auth_factors).where(auth_factors.c.account_id == account_id))
    await session.execute(
        update(accounts)
        .where(accounts.c.id == account_id)
        .values(
            email=anonymized_address(account_id), deleted_at=occasion.now, updated_at=occasion.now
        )
    )
    await _write_event(session, occasion, DELETION_COMPLETED, account_id)
    await port.queue(session, AccountDeletedEmail(recipient=address, language=language))
    return AccountDeleted(account_id=account_id)


async def _write_event(
    session: AsyncSession, occasion: Occasion, action: str, account_id: uuid.UUID
) -> None:
    await session.execute(
        insert(auth_events).values(
            id=uuid.uuid7(),
            occurred_at=occasion.now,
            actor_type=ACCOUNT_ACTOR,
            actor_id=account_id,
            action=action,
            target_type=ACCOUNT_TARGET,
            target_id=account_id,
            details={},
            request_id=occasion.request_id,
        )
    )


async def accounts_to_resume(session: AsyncSession, limit: int) -> list[uuid.UUID]:
    """The accounts blocked for their deletion whose deletion has not finished, oldest first.

    A task that gave up, or never ran, leaves an account in this state: the person cannot sign in
    to ask again, so the application queues the completion again for each (it is idempotent).
    """
    rows = await session.scalars(
        select(accounts.c.id)
        .where(accounts.c.status == BEING_DELETED, accounts.c.deleted_at.is_(None))
        .order_by(accounts.c.updated_at, accounts.c.id)
        .limit(limit)
    )
    return list(rows)
