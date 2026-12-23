"""Sign-up of a person a provider announces: a request, then a completion (ADR-0070 point 4).

The first arrival of a sign-in method no account holds creates no account. The address the
provider announces is only a claim (ADR-0017): it receives one email, with a single-use link, and
using the link creates the account with the sign-in method `(issuer, subject)` attached and no
password. An address that already has an account gets the notice that says so, and nothing is
attached or created: accounts are never merged by address (ADR-0070 point 2). A provider that does
not say the address is verified, or announces none, gets no email at all.

Built like `sign_up`: the services receive the session of the caller's transaction and never
commit (ADR-0072), the email goes through the application's port, and a business outcome is
returned, never raised (ADR-0091).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.emails import normalize_email
from foundation_auth.oidc import Identity
from foundation_auth.session_store import start_session
from foundation_auth.sessions import SessionLifetimes
from foundation_auth.sign_up import (
    ACCOUNT_ACTOR,
    ACCOUNT_TARGET,
    ACTIVE,
    DEFAULT_LINK_LIFETIME,
    SIGN_UP_COMPLETED,
    UNIQUE_ADDRESS,
    AccountCreatedHook,
    AccountExistsEmail,
    AddressTaken,
    EmailPort,
    LinkNotUsable,
    ProviderSignUpLinkEmail,
    SignUpCompleted,
    SignUpOutcome,
)
from foundation_auth.tables import accounts, auth_events, auth_tokens, sign_in_methods
from foundation_auth.tokens import hash_token, issue_token

OIDC_SIGN_UP_PURPOSE: Final = "oidc_sign_up"


@dataclass(frozen=True)
class ProviderSignUpAsked:
    """The provider's identity of a person with no account, and the language of the email."""

    issuer: str
    identity: Identity
    language: str
    # The hash of the value the browser that signed in at the provider holds in a cookie: the
    # link must be used in that browser, so a link forwarded to someone else creates nothing.
    browser_hash: bytes


@dataclass(frozen=True)
class ProviderSignUpAnswered:
    """An email was queued: the link, or the notice that the address has an account.

    The caller answers the same words in both cases, so the answer tells nobody whether an
    address has an account.
    """


@dataclass(frozen=True)
class ProviderAddressNotUsable:
    """The provider announced no address, a malformed one, or one it does not say is verified:
    nothing is stored and no email is written."""


async def request_provider_sign_up(
    session: AsyncSession,
    port: EmailPort,
    asked: ProviderSignUpAsked,
    now: dt.datetime,
    lifetime: dt.timedelta = DEFAULT_LINK_LIFETIME,
) -> ProviderSignUpAnswered | ProviderAddressNotUsable:
    """Ask for the one email the announced address gets, whether it has an account or not."""
    identity = asked.identity
    address = None if identity.email is None else normalize_email(identity.email)
    if address is None or not identity.email_verified:
        return ProviderAddressNotUsable()
    existing = await session.scalar(select(accounts.c.id).where(accounts.c.email == address))
    if existing is not None:
        await port.queue(session, AccountExistsEmail(recipient=address, language=asked.language))
        return ProviderSignUpAnswered()
    token = issue_token()
    expires_at = now + lifetime
    await session.execute(
        insert(auth_tokens).values(
            id=uuid.uuid7(),
            purpose=OIDC_SIGN_UP_PURPOSE,
            token_hash=token.token_hash,
            account_id=None,
            email=address,
            language=asked.language,
            issuer=asked.issuer,
            subject=identity.subject,
            browser_hash=asked.browser_hash,
            created_at=now,
            expires_at=expires_at,
        )
    )
    await port.queue(
        session,
        ProviderSignUpLinkEmail(
            recipient=address, language=asked.language, token=token.value, expires_at=expires_at
        ),
    )
    return ProviderSignUpAnswered()


@dataclass(frozen=True)
class ProviderSignUpCompletion:
    """What a person sent to complete: the link's token."""

    token_value: str = field(repr=False)
    # The value of the browser's cookie, if it sent one: it must be the one the link was made for.
    browser_value: str | None = field(repr=False)
    request_id: str | None


async def complete_provider_sign_up(
    session: AsyncSession,
    completion: ProviderSignUpCompletion,
    now: dt.datetime,
    lifetimes: SessionLifetimes,
    on_account_created: AccountCreatedHook,
) -> SignUpOutcome:
    """Consume the link and create the account with the provider's sign-in method and its first
    session. The caller rolls back for any outcome but `SignUpCompleted`.

    The token row is locked, so two completions of one link run one after the other and the second
    finds it used. A sign-in method that an account holds since the link was sent, or an address
    that has an account since, is refused: the unique constraints are the last guard.
    """
    token_hash = hash_token(completion.token_value)
    browser_hash = (
        None if completion.browser_value is None else hash_token(completion.browser_value)
    )
    if token_hash is None or browser_hash is None:
        return LinkNotUsable()
    link = (
        await session.execute(
            select(
                auth_tokens.c.id, auth_tokens.c.email, auth_tokens.c.issuer, auth_tokens.c.subject
            )
            .where(
                auth_tokens.c.token_hash == token_hash,
                auth_tokens.c.purpose == OIDC_SIGN_UP_PURPOSE,
                auth_tokens.c.browser_hash == browser_hash,
                auth_tokens.c.consumed_at.is_(None),
                auth_tokens.c.expires_at > now,
            )
            .limit(1)
            .with_for_update()
        )
    ).first()
    if link is None:
        return LinkNotUsable()
    taken = await session.scalar(select(accounts.c.id).where(accounts.c.email == link.email))
    if taken is not None:
        return AddressTaken()
    consumed = await session.scalar(
        update(auth_tokens)
        .where(
            auth_tokens.c.id == link.id,
            auth_tokens.c.consumed_at.is_(None),
            auth_tokens.c.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(auth_tokens.c.id)
    )
    if consumed is None:
        return LinkNotUsable()

    account_id = uuid.uuid7()
    try:
        await session.execute(
            insert(accounts).values(
                id=account_id,
                status=ACTIVE,
                email=link.email,
                email_verified_at=now,
                created_at=now,
                updated_at=now,
            )
        )
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != UNIQUE_ADDRESS:
            raise
        return AddressTaken()
    # One statement decides: a subject some account holds since the link was sent attaches to
    # nothing (`ON CONFLICT DO NOTHING` leaves the transaction usable for the caller's rollback).
    attached = await session.scalar(
        postgresql_insert(sign_in_methods)
        .values(id=uuid.uuid7(), account_id=account_id, issuer=link.issuer, subject=link.subject)
        .on_conflict_do_nothing()
        .returning(sign_in_methods.c.id)
    )
    if attached is None:
        return LinkNotUsable()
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
        email=link.email,
        session_token=started.token,
        session_expires_at=started.expires_at,
    )
