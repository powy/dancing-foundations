"""Password reset by email: a request, then a completion with a new password (C02, ADR-0070).

A request writes a single-use token for an account that can sign in with a password and asks for
one email; for any other address it writes nothing and sends nothing, and the caller answers the
same words, so the answer tells nobody whether an address has an account. Completion consumes the
token, replaces the password's hash, consumes the account's other reset links, ends every session
of the account and asks for a notice that the password changed. It does not sign the person in.

The services receive the session of the caller's transaction and never commit (ADR-0072); the
emails go through a port the application implements, so they are written in the same transaction
and leave after the commit. A business outcome the caller handles on purpose is returned, never
raised (ADR-0091).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Final, Protocol

from sqlalchemy import Select, delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.sign_up import (
    ACCOUNT_ACTOR,
    ACCOUNT_TARGET,
    ACTIVE,
    LOCAL_ISSUER,
    LinkNotUsable,
)
from foundation_auth.tables import (
    accounts,
    auth_events,
    auth_tokens,
    credentials,
    sessions,
    sign_in_methods,
)
from foundation_auth.tokens import hash_token, issue_token

RESET_PURPOSE: Final = "password_reset"
DEFAULT_RESET_LIFETIME: Final = dt.timedelta(minutes=30)
RESET_COMPLETED: Final = "auth.password_reset_completed"


@dataclass(frozen=True)
class PasswordResetLinkEmail:
    """The email of an account that asked to reset its password: it carries the link's token."""

    recipient: str
    language: str
    token: str
    expires_at: dt.datetime

    def __repr__(self) -> str:
        # The token is a secret that stays out of logs and failed assertions.
        return (
            "PasswordResetLinkEmail(recipient=<redacted>, "
            f"language={self.language!r}, token=<redacted>)"
        )


@dataclass(frozen=True)
class PasswordChangedEmail:
    """The notice that the password of the account changed."""

    recipient: str
    language: str

    def __repr__(self) -> str:
        return f"PasswordChangedEmail(recipient=<redacted>, language={self.language!r})"


ResetEmail = PasswordResetLinkEmail | PasswordChangedEmail


class ResetEmailPort(Protocol):
    """What the application provides: write the email in the caller's transaction."""

    async def queue(self, session: AsyncSession, email: ResetEmail) -> None: ...


@dataclass(frozen=True)
class PasswordResetAsked:
    """What a person asked: the normalized address and the language of the email."""

    address: str
    language: str


async def request_password_reset(
    session: AsyncSession,
    port: ResetEmailPort,
    asked: PasswordResetAsked,
    now: dt.datetime,
    lifetime: dt.timedelta = DEFAULT_RESET_LIFETIME,
) -> None:
    """Store a link and queue its email, for an active account that has a password.

    For any other address nothing is written. A request again sends a new link; the earlier ones
    stay valid until they expire or a reset completes.
    """
    account_id: uuid.UUID | None = await session.scalar(
        select(accounts.c.id)
        .join(sign_in_methods, sign_in_methods.c.account_id == accounts.c.id)
        .join(credentials, credentials.c.sign_in_method_id == sign_in_methods.c.id)
        .where(
            accounts.c.email == asked.address,
            accounts.c.status == ACTIVE,
            sign_in_methods.c.issuer == LOCAL_ISSUER,
        )
    )
    if account_id is None:
        return
    token = issue_token()
    expires_at = now + lifetime
    await session.execute(
        insert(auth_tokens).values(
            id=uuid.uuid7(),
            purpose=RESET_PURPOSE,
            token_hash=token.token_hash,
            account_id=account_id,
            email=asked.address,
            language=None,
            created_at=now,
            expires_at=expires_at,
        )
    )
    await port.queue(
        session,
        PasswordResetLinkEmail(
            recipient=asked.address,
            language=asked.language,
            token=token.value,
            expires_at=expires_at,
        ),
    )


def _usable_link(token_hash: bytes, now: dt.datetime) -> Select[tuple[uuid.UUID, uuid.UUID, str]]:
    return (
        select(auth_tokens.c.id, auth_tokens.c.account_id, auth_tokens.c.email)
        .join(accounts, accounts.c.id == auth_tokens.c.account_id)
        .where(
            auth_tokens.c.token_hash == token_hash,
            auth_tokens.c.purpose == RESET_PURPOSE,
            auth_tokens.c.consumed_at.is_(None),
            auth_tokens.c.expires_at > now,
            # The link went to the address the account has now, and the account may sign in.
            accounts.c.email == auth_tokens.c.email,
            accounts.c.status == ACTIVE,
        )
        .limit(1)
    )


async def reset_link_is_usable(
    session: AsyncSession, token_value: str, now: dt.datetime
) -> LinkNotUsable | None:
    """Why a link cannot complete a reset, or `None` when it can: no write, no lock.

    It lets the caller refuse a dead link before it spends the cost of hashing a password.
    """
    token_hash = hash_token(token_value)
    if token_hash is None:
        return LinkNotUsable()
    link = (await session.execute(_usable_link(token_hash, now))).first()
    return LinkNotUsable() if link is None else None


@dataclass(frozen=True)
class PasswordResetCompletion:
    """What a person sent to complete: the link's token, the hash of the new password, and the
    language of the notice."""

    token_value: str = field(repr=False)
    password_hash: str = field(repr=False)
    language: str
    request_id: str | None


@dataclass(frozen=True)
class PasswordResetCompleted:
    """The password is replaced and the account's sessions are ended."""

    account_id: uuid.UUID


PasswordResetOutcome = PasswordResetCompleted | LinkNotUsable


async def complete_password_reset(
    session: AsyncSession,
    port: ResetEmailPort,
    completion: PasswordResetCompletion,
    now: dt.datetime,
) -> PasswordResetOutcome:
    """Consume the link and replace the password; end every session of the account.

    Every decision is taken before the first write: the token row is locked, so two completions of
    one link run one after the other and the second finds it used. The caller rolls back for any
    outcome but `PasswordResetCompleted`.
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

    # One conditional statement consumes the link, and with it every other link of the account.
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
            auth_tokens.c.purpose == RESET_PURPOSE,
            auth_tokens.c.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    replaced = await session.scalar(
        update(credentials)
        .where(
            credentials.c.sign_in_method_id.in_(
                select(sign_in_methods.c.id).where(
                    sign_in_methods.c.account_id == account_id,
                    sign_in_methods.c.issuer == LOCAL_ISSUER,
                )
            )
        )
        .values(password_hash=completion.password_hash)
        .returning(credentials.c.sign_in_method_id)
    )
    if replaced is None:
        # An account with no password cannot have asked for a link; the caller rolls back.
        return LinkNotUsable()
    await session.execute(delete(sessions).where(sessions.c.account_id == account_id))
    await session.execute(
        insert(auth_events).values(
            id=uuid.uuid7(),
            occurred_at=now,
            actor_type=ACCOUNT_ACTOR,
            actor_id=account_id,
            action=RESET_COMPLETED,
            target_type=ACCOUNT_TARGET,
            target_id=account_id,
            details={},
            request_id=completion.request_id,
        )
    )
    await port.queue(session, PasswordChangedEmail(recipient=address, language=completion.language))
    return PasswordResetCompleted(account_id=account_id)
