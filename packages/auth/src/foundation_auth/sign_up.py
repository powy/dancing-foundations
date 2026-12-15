"""Sign-up by email: a request, then a completion with a password (C02, ADR-0070 point 4).

No account exists before its address is verified. A request writes a single-use token for the
address and asks for one email; completion consumes the token and creates the account, its local
sign-in method, its password and its first session in one transaction. The services receive the
session of the caller's transaction and never commit (ADR-0072); the email goes through a port the
application implements, so it is written in the same transaction and leaves after the commit.

A business outcome the caller handles on purpose is returned, never raised (ADR-0091).
"""

import datetime as dt
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Final, Protocol

from sqlalchemy import Select, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.sessions import SessionLifetimes
from foundation_auth.tables import (
    accounts,
    auth_events,
    auth_tokens,
    credentials,
    sessions,
    sign_in_methods,
)
from foundation_auth.tokens import IssuedToken, hash_token, issue_token

SIGN_UP_PURPOSE: Final = "sign_up"
LOCAL_ISSUER: Final = "local"
DEFAULT_LINK_LIFETIME: Final = dt.timedelta(hours=24)
ACTIVE: Final = "active"
UNIQUE_ADDRESS: Final = "uq_accounts_email"
COOKIE_TRANSPORT: Final = "cookie"
SIGN_UP_COMPLETED: Final = "auth.sign_up_completed"
ACCOUNT_ACTOR: Final = "account"
ACCOUNT_TARGET: Final = "account"


@dataclass(frozen=True)
class SignUpLinkEmail:
    """The email of an address with no account: it carries the single-use link's token."""

    recipient: str
    language: str
    token: str
    expires_at: dt.datetime

    def __repr__(self) -> str:
        # The token is a secret that stays out of logs and failed assertions.
        return (
            f"SignUpLinkEmail(recipient=<redacted>, language={self.language!r}, token=<redacted>)"
        )


@dataclass(frozen=True)
class AccountExistsEmail:
    """The email of an address that already has an account: it says so, and offers to sign in."""

    recipient: str
    language: str

    def __repr__(self) -> str:
        return f"AccountExistsEmail(recipient=<redacted>, language={self.language!r})"


AuthEmail = SignUpLinkEmail | AccountExistsEmail


class EmailPort(Protocol):
    """What the application provides: write the email in the caller's transaction."""

    async def queue(self, session: AsyncSession, email: AuthEmail) -> None: ...


@dataclass(frozen=True)
class SignUpAsked:
    """What a person asked: the normalized address and the language of the email."""

    address: str
    language: str


async def request_sign_up(
    session: AsyncSession,
    port: EmailPort,
    asked: SignUpAsked,
    now: dt.datetime,
    lifetime: dt.timedelta = DEFAULT_LINK_LIFETIME,
) -> None:
    """Ask for the one email an address gets: a link when it has no account, a notice otherwise.

    The address is the normalized form. The caller answers the same words in both cases, so the
    answer tells nobody whether an address has an account. A request again sends a new link; the
    earlier ones stay valid until they expire.
    """
    address, language = asked.address, asked.language
    existing = await session.scalar(select(accounts.c.id).where(accounts.c.email == address))
    if existing is not None:
        await port.queue(session, AccountExistsEmail(recipient=address, language=language))
        return
    token = issue_token()
    expires_at = now + lifetime
    await session.execute(
        insert(auth_tokens).values(
            id=uuid.uuid7(),
            purpose=SIGN_UP_PURPOSE,
            token_hash=token.token_hash,
            account_id=None,
            email=address,
            language=language,
            created_at=now,
            expires_at=expires_at,
        )
    )
    await port.queue(
        session,
        SignUpLinkEmail(
            recipient=address, language=language, token=token.value, expires_at=expires_at
        ),
    )


def _usable_link(token_hash: bytes, now: dt.datetime) -> Select[tuple[uuid.UUID, str]]:
    return (
        select(auth_tokens.c.id, auth_tokens.c.email)
        .where(
            auth_tokens.c.token_hash == token_hash,
            auth_tokens.c.purpose == SIGN_UP_PURPOSE,
            auth_tokens.c.consumed_at.is_(None),
            auth_tokens.c.expires_at > now,
        )
        .limit(1)
    )


async def link_is_usable(
    session: AsyncSession, token_value: str, now: dt.datetime
) -> LinkNotUsable | AddressTaken | None:
    """Why a link cannot complete a sign-up, or `None` when it can: no write, no lock.

    It lets the caller refuse a dead link, or one whose address has an account since, before it
    spends the cost of hashing a password, so a link that can never be used up cannot make the
    server hash again and again.
    """
    token_hash = hash_token(token_value)
    if token_hash is None:
        return LinkNotUsable()
    link = (await session.execute(_usable_link(token_hash, now))).first()
    if link is None:
        return LinkNotUsable()
    taken = await session.scalar(select(accounts.c.id).where(accounts.c.email == link.email))
    return None if taken is None else AddressTaken()


@dataclass(frozen=True)
class SignUpCompleted:
    """The account exists and signed in: `session_token` goes to the client once."""

    account_id: uuid.UUID
    email: str
    session_token: IssuedToken
    session_expires_at: dt.datetime


@dataclass(frozen=True)
class LinkNotUsable:
    """Unknown, malformed, expired or already used: nothing tells which."""


@dataclass(frozen=True)
class AddressTaken:
    """An account with the address appeared since the link was sent."""


SignUpOutcome = SignUpCompleted | LinkNotUsable | AddressTaken

AccountCreatedHook = Callable[[AsyncSession, uuid.UUID, dt.datetime], Awaitable[None]]


@dataclass(frozen=True)
class SignUpCompletion:
    """What a person sent to complete: the link's token and the hash of the password they chose."""

    token_value: str = field(repr=False)
    password_hash: str = field(repr=False)
    request_id: str | None


async def complete_sign_up(
    session: AsyncSession,
    completion: SignUpCompletion,
    now: dt.datetime,
    lifetimes: SessionLifetimes,
    on_account_created: AccountCreatedHook,
) -> SignUpOutcome:
    """Consume the link and create the account with its password and its first session.

    Every decision is taken before the first write: the token row is locked, so two completions
    of one link run one after the other and the second finds it used. `on_account_created` is the
    application's transactional extension (the terms it records, later the personal
    organization): it runs on the same session. The caller rolls back for any outcome but
    `SignUpCompleted`.
    """
    token_hash = hash_token(completion.token_value)
    if token_hash is None:
        return LinkNotUsable()
    link = (await session.execute(_usable_link(token_hash, now).with_for_update())).first()
    if link is None:
        return LinkNotUsable()
    link_id: uuid.UUID = link.id
    address: str = link.email
    taken = await session.scalar(select(accounts.c.id).where(accounts.c.email == address))
    if taken is not None:
        return AddressTaken()

    account_id = uuid.uuid7()
    method_id = uuid.uuid7()
    # One conditional statement consumes the link (`stored-formats.md`); the lock above makes a
    # second completion wait and find it used.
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
    try:
        await session.execute(
            insert(accounts).values(
                id=account_id,
                status=ACTIVE,
                email=address,
                email_verified_at=now,
                created_at=now,
                updated_at=now,
            )
        )
    except IntegrityError as error:
        # Two links for one address completed at once: the unique constraint is the last guard.
        # Any other constraint is a bug, raised and answered once at the edge.
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != UNIQUE_ADDRESS:
            raise
        return AddressTaken()
    await session.execute(
        insert(sign_in_methods).values(
            id=method_id, account_id=account_id, issuer=LOCAL_ISSUER, subject=str(account_id)
        )
    )
    await session.execute(
        insert(credentials).values(
            sign_in_method_id=method_id, password_hash=completion.password_hash
        )
    )
    started = await start_session(session, account_id=account_id, now=now, lifetimes=lifetimes)
    await session.execute(
        insert(auth_events).values(
            id=uuid.uuid7(),
            occurred_at=now,
            actor_type=ACCOUNT_ACTOR,
            actor_id=account_id,
            action=SIGN_UP_COMPLETED,
            target_type=ACCOUNT_TARGET,
            target_id=account_id,
            details={},
            request_id=completion.request_id,
        )
    )
    await on_account_created(session, account_id, now)
    return SignUpCompleted(
        account_id=account_id,
        email=address,
        session_token=started.token,
        session_expires_at=started.expires_at,
    )


@dataclass(frozen=True)
class StartedSession:
    token: IssuedToken
    expires_at: dt.datetime


async def start_session(
    session: AsyncSession,
    *,
    account_id: uuid.UUID,
    now: dt.datetime,
    lifetimes: SessionLifetimes,
) -> StartedSession:
    """Store a new cookie session for the account and return the token to send, once."""
    token = issue_token()
    expires_at = lifetimes.expires_at(now)
    await session.execute(
        insert(sessions).values(
            id=uuid.uuid7(),
            account_id=account_id,
            token_hash=token.token_hash,
            transport=COOKIE_TRANSPORT,
            aal=1,
            created_at=now,
            last_seen_at=now,
            reauthenticated_at=now,
            expires_at=expires_at,
        )
    )
    return StartedSession(token=token, expires_at=expires_at)
