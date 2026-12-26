"""Email change: a request from a signed-in account, then a confirmation from the new address.

A request (the caller has checked the recent re-authentication of ADR-0070) writes a single-use
token that holds the new address and asks for two emails: a link to the new address, and a notice
to the current one. The address of the account changes only when the link is used: completion
consumes the token, sets the new address and tells the old one. A request for an address the
account already has, or that another account has, writes and sends nothing, and the caller answers
the same words, so the answer tells nobody whether an address has an account.

The services receive the session of the caller's transaction and never commit (ADR-0072); the
emails go through a port the application implements. A business outcome the caller handles on
purpose is returned, never raised (ADR-0091).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Final, Protocol

from sqlalchemy import Select, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.reauthentication import find_current_session
from foundation_auth.session_store import end_other_sessions
from foundation_auth.sessions import BEARER_TRANSPORT, SessionLifetimes
from foundation_auth.sign_up import (
    ACCOUNT_ACTOR,
    ACCOUNT_TARGET,
    ACTIVE,
    UNIQUE_ADDRESS,
    AddressTaken,
    LinkNotUsable,
)
from foundation_auth.tables import accounts, auth_events, auth_tokens
from foundation_auth.tokens import hash_token, issue_token

EMAIL_CHANGE_PURPOSE: Final = "email_change"
DEFAULT_EMAIL_CHANGE_LIFETIME: Final = dt.timedelta(minutes=30)
EMAIL_CHANGE_REQUESTED: Final = "auth.email_change_requested"
EMAIL_CHANGED: Final = "auth.email_changed"


@dataclass(frozen=True)
class EmailChangeLinkEmail:
    """The email to the new address: it carries the link's token."""

    recipient: str
    language: str
    token: str
    expires_at: dt.datetime

    def __repr__(self) -> str:
        # The token is a secret that stays out of logs and failed assertions.
        return (
            "EmailChangeLinkEmail(recipient=<redacted>, "
            f"language={self.language!r}, token=<redacted>)"
        )


@dataclass(frozen=True)
class EmailChangeRequestedEmail:
    """The notice to the current address that a change of address was asked."""

    recipient: str
    language: str

    def __repr__(self) -> str:
        return f"EmailChangeRequestedEmail(recipient=<redacted>, language={self.language!r})"


@dataclass(frozen=True)
class EmailChangedEmail:
    """The notice to the former address that the account has another address now."""

    recipient: str
    language: str

    def __repr__(self) -> str:
        return f"EmailChangedEmail(recipient=<redacted>, language={self.language!r})"


EmailChangeEmail = EmailChangeLinkEmail | EmailChangeRequestedEmail | EmailChangedEmail


class EmailChangeEmailPort(Protocol):
    """What the application provides: write the email in the caller's transaction."""

    async def queue(self, session: AsyncSession, email: EmailChangeEmail) -> None: ...


@dataclass(frozen=True)
class EmailChangeAsked:
    """What the account asked: the normalized new address and the language of the emails."""

    account_id: uuid.UUID
    new_address: str
    language: str
    request_id: str | None


async def request_email_change(
    session: AsyncSession,
    port: EmailChangeEmailPort,
    asked: EmailChangeAsked,
    now: dt.datetime,
    lifetime: dt.timedelta = DEFAULT_EMAIL_CHANGE_LIFETIME,
) -> bool:
    """Store a link and queue the two emails; `False` when nothing was written.

    Nothing is written for an account that may not sign in, for the address the account has and
    for an address another account has. An earlier link of the account that is still unused is
    consumed: the last request is the one that counts.
    """
    current: str | None = await session.scalar(
        select(accounts.c.email).where(
            accounts.c.id == asked.account_id, accounts.c.status == ACTIVE
        )
    )
    if current is None or current == asked.new_address:
        return False
    taken = await session.scalar(select(accounts.c.id).where(accounts.c.email == asked.new_address))
    if taken is not None:
        return False
    await session.execute(
        update(auth_tokens)
        .where(
            auth_tokens.c.account_id == asked.account_id,
            auth_tokens.c.purpose == EMAIL_CHANGE_PURPOSE,
            auth_tokens.c.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    token = issue_token()
    expires_at = now + lifetime
    await session.execute(
        insert(auth_tokens).values(
            id=uuid.uuid7(),
            purpose=EMAIL_CHANGE_PURPOSE,
            token_hash=token.token_hash,
            account_id=asked.account_id,
            email=asked.new_address,
            language=None,
            created_at=now,
            expires_at=expires_at,
        )
    )
    await _log(session, asked.account_id, EMAIL_CHANGE_REQUESTED, now, asked.request_id)
    await port.queue(
        session,
        EmailChangeLinkEmail(
            recipient=asked.new_address,
            language=asked.language,
            token=token.value,
            expires_at=expires_at,
        ),
    )
    await port.queue(session, EmailChangeRequestedEmail(recipient=current, language=asked.language))
    return True


def _usable_link(token_hash: bytes, now: dt.datetime) -> Select[tuple[uuid.UUID, uuid.UUID, str]]:
    return (
        select(auth_tokens.c.id, auth_tokens.c.account_id, auth_tokens.c.email)
        .join(accounts, accounts.c.id == auth_tokens.c.account_id)
        .where(
            auth_tokens.c.token_hash == token_hash,
            auth_tokens.c.purpose == EMAIL_CHANGE_PURPOSE,
            auth_tokens.c.consumed_at.is_(None),
            auth_tokens.c.expires_at > now,
            accounts.c.status == ACTIVE,
        )
        .limit(1)
    )


@dataclass(frozen=True)
class ConfirmingBearer:
    """The bearer token a confirmation was sent with, and how long such a session lives."""

    token_value: str = field(repr=False)
    lifetimes: SessionLifetimes


@dataclass(frozen=True)
class EmailChangeCompletion:
    """What a person sent to confirm: the link's token and the language of the notice, with the
    bearer token of the request, if any (a cookie is not given here)."""

    token_value: str = field(repr=False)
    language: str
    request_id: str | None
    bearer: ConfirmingBearer | None = None


@dataclass(frozen=True)
class EmailChanged:
    """The account has its new address; the old one is told."""

    account_id: uuid.UUID


EmailChangeOutcome = EmailChanged | LinkNotUsable | AddressTaken


async def complete_email_change(
    session: AsyncSession,
    port: EmailChangeEmailPort,
    completion: EmailChangeCompletion,
    now: dt.datetime,
) -> EmailChangeOutcome:
    """Consume the link and set the new address, verified now; tell the former address.

    Every decision is taken before the first write: the token row is locked, so two completions of
    one link run one after the other and the second finds it used. The caller rolls back for any
    outcome but `EmailChanged`.

    A usable bearer session of the account that confirms the change is kept, and every other
    session of the account ends: its token cannot be replaced in place (ADR-0107). Without one,
    sessions are left as they are: the change needed a recent proof of identity, and the
    account's password did not change.
    """
    token_hash = hash_token(completion.token_value)
    if token_hash is None:
        return LinkNotUsable()
    link = (await session.execute(_usable_link(token_hash, now).with_for_update())).first()
    if link is None:
        return LinkNotUsable()
    link_id: uuid.UUID = link.id
    account_id: uuid.UUID = link.account_id
    address: str = link.email
    former: str | None = await session.scalar(
        select(accounts.c.email).where(accounts.c.id == account_id)
    )
    taken = await session.scalar(select(accounts.c.id).where(accounts.c.email == address))
    if former is None or taken is not None:
        # Another account has the address since the link was sent (or this one already has it).
        return AddressTaken()

    consumed = await session.scalar(
        update(auth_tokens)
        .where(
            auth_tokens.c.id == link_id,
            auth_tokens.c.consumed_at.is_(None),
            auth_tokens.c.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(auth_tokens.c.id)
    )
    if consumed is None:
        return LinkNotUsable()
    await session.execute(
        update(auth_tokens)
        .where(
            auth_tokens.c.account_id == account_id,
            auth_tokens.c.purpose == EMAIL_CHANGE_PURPOSE,
            auth_tokens.c.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    try:
        await session.execute(
            update(accounts)
            .where(accounts.c.id == account_id)
            .values(email=address, email_verified_at=now, updated_at=now)
        )
    except IntegrityError as error:
        # Two accounts confirmed the same address at once: the unique constraint is the last guard.
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != UNIQUE_ADDRESS:
            raise
        return AddressTaken()
    if completion.bearer is not None:
        await _keep_only_its_session(session, account_id, completion.bearer, now)
    await _log(session, account_id, EMAIL_CHANGED, now, completion.request_id)
    await port.queue(session, EmailChangedEmail(recipient=former, language=completion.language))
    return EmailChanged(account_id=account_id)


async def _keep_only_its_session(
    session: AsyncSession, account_id: uuid.UUID, bearer: ConfirmingBearer, now: dt.datetime
) -> None:
    """End the account's sessions but the token's, when it stands for one of that account.

    It runs once the address is written, so a refused change records no use of the session.
    """
    current = await find_current_session(
        session, bearer.token_value, now, bearer.lifetimes, transport=BEARER_TRANSPORT
    )
    if current is not None and current.account_id == account_id:
        await end_other_sessions(session, account_id, kept_session_id=current.session_id)


async def _log(
    session: AsyncSession,
    account_id: uuid.UUID,
    action: str,
    now: dt.datetime,
    request_id: str | None,
) -> None:
    await session.execute(
        insert(auth_events).values(
            id=uuid.uuid7(),
            occurred_at=now,
            actor_type=ACCOUNT_ACTOR,
            actor_id=account_id,
            action=action,
            target_type=ACCOUNT_TARGET,
            target_id=account_id,
            details={},
            request_id=request_id,
        )
    )
