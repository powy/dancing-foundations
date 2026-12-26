"""The statements of the OIDC adapter: the exchange record and its outcomes (ADR-0017, ADR-0070).

- the short-lived server-side record of an exchange (`begin_exchange`, `consume_exchange`), never
  the session cookie: the `state` is stored hashed and consumed by one statement, so a replayed
  return finds nothing;
- the outcomes that touch accounts: `record_oidc_sign_in`, `record_oidc_reauthentication` and
  `record_oidc_link`.

An address a provider announces never proves ownership of an account (ADR-0017, "Account
linking"): a sign-in finds the account by issuer and subject only, and an unknown subject signs
nobody in and creates and links nothing here, whatever address and `email_verified` it carries
(the caller may start a sign-up by email, `oidc_sign_up.py`); a linking attaches the subject to
the account of the session the exchange started from, never to an account found by address.

The services receive the session of the caller's transaction and never commit (ADR-0072).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Final, Literal

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.oidc import EXCHANGE_LIFETIME, Identity, Purpose, StartedExchange
from foundation_auth.reauthentication import (
    REAUTHENTICATED,
    REAUTHENTICATION_FAILED,
    Reauthenticated,
    ReauthenticationRefused,
)
from foundation_auth.session_store import StartedSession, end_session, start_session
from foundation_auth.sessions import is_recent
from foundation_auth.sign_in import SIGN_IN_FAILED, SIGN_IN_SUCCEEDED, Occasion, OpenSession
from foundation_auth.sign_up import ACCOUNT_ACTOR, ACCOUNT_TARGET, ACTIVE
from foundation_auth.tables import accounts, auth_events, oidc_exchanges, sessions, sign_in_methods
from foundation_auth.tokens import hash_token, issue_token

OIDC_METHOD_DETAILS: Final = {"method": "oidc"}
SIGN_IN_METHOD_LINKED: Final = "auth.sign_in_method_linked"
SIGN_IN_METHOD_LINK_FAILED: Final = "auth.sign_in_method_link_failed"


async def begin_exchange(
    session: AsyncSession,
    *,
    purpose: Purpose,
    session_id: uuid.UUID | None,
    now: dt.datetime,
) -> StartedExchange:
    """Store a new exchange; a re-authentication names the session it starts from."""
    state = issue_token()
    nonce = issue_token().value
    code_verifier = issue_token().value
    browser = issue_token()
    await session.execute(
        insert(oidc_exchanges).values(
            state_hash=state.token_hash,
            purpose=purpose.value,
            nonce=nonce,
            code_verifier=code_verifier,
            browser_hash=browser.token_hash,
            session_id=session_id,
            created_at=now,
            expires_at=now + EXCHANGE_LIFETIME,
        )
    )
    return StartedExchange(
        state=state.value, nonce=nonce, code_verifier=code_verifier, browser=browser.value
    )


@dataclass(frozen=True)
class Exchange:
    """An exchange found at the return, now consumed."""

    purpose: Purpose
    nonce: str
    code_verifier: str = field(repr=False)
    session_id: uuid.UUID | None
    created_at: dt.datetime


async def consume_exchange(
    session: AsyncSession, state_value: str, browser_value: str | None, now: dt.datetime
) -> Exchange | None:
    """The exchange a returned `state` stands for, consumed by the same statement, or `None`.

    `None` is a `state` that is unknown, malformed, expired or already used: the return is
    refused whatever the reason (ADR-0017).
    """
    state_hash = hash_token(state_value)
    browser_hash = None if browser_value is None else hash_token(browser_value)
    if state_hash is None or browser_hash is None:
        return None
    row = (
        await session.execute(
            update(oidc_exchanges)
            .where(
                oidc_exchanges.c.state_hash == state_hash,
                oidc_exchanges.c.browser_hash == browser_hash,
                oidc_exchanges.c.consumed_at.is_(None),
                oidc_exchanges.c.expires_at > now,
            )
            .values(consumed_at=now)
            .returning(
                oidc_exchanges.c.purpose,
                oidc_exchanges.c.nonce,
                oidc_exchanges.c.code_verifier,
                oidc_exchanges.c.session_id,
                oidc_exchanges.c.created_at,
            )
        )
    ).first()
    if row is None:
        return None
    return Exchange(
        purpose=Purpose(row.purpose),
        nonce=row.nonce,
        code_verifier=row.code_verifier,
        session_id=row.session_id,
        created_at=row.created_at,
    )


async def _write_event(
    session: AsyncSession,
    occasion: Occasion,
    action: str,
    account_id: uuid.UUID | None,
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
            details=OIDC_METHOD_DETAILS,
            request_id=occasion.request_id,
        )
    )


async def record_oidc_refused(session: AsyncSession, purpose: Purpose, occasion: Occasion) -> None:
    """Write the log line of a return that was refused before any account was looked at: a
    `state` that is not ours, a provider that failed, a token that did not check out. Nobody is
    named: the person is not known until the token is."""
    actions = {
        Purpose.SIGN_IN: SIGN_IN_FAILED,
        Purpose.REAUTHENTICATE: REAUTHENTICATION_FAILED,
        Purpose.LINK: SIGN_IN_METHOD_LINK_FAILED,
    }
    action = actions[purpose]
    await _write_event(session, occasion, action, None)


@dataclass(frozen=True)
class OidcSignedIn:
    account_id: uuid.UUID
    started: StartedSession


@dataclass(frozen=True)
class OidcNotSignedIn:
    """No sign-in: the subject is unknown, or its account may not sign in.

    An unknown subject is not an account to create or to link, even when its address is one an
    account has (ADR-0017); for an unknown subject the caller may send the email of a sign-up
    (`oidc_sign_up.request_provider_sign_up`), otherwise it sends the person back to sign in.
    """

    reason: Literal["unknown_subject", "account_unavailable"]


async def record_oidc_sign_in(
    session: AsyncSession,
    *,
    issuer: str,
    identity: Identity,
    occasion: Occasion,
    opening: OpenSession,
) -> OidcSignedIn | OidcNotSignedIn:
    """Sign in the account that holds the sign-in method `(issuer, subject)`, or nobody.

    Found by issuer and subject only: the address of `identity` is not read. The session the
    request carried is ended (rotation at sign-in, ADR-0018).
    """
    row = (
        await session.execute(
            select(accounts.c.id, accounts.c.status)
            .join(sign_in_methods, sign_in_methods.c.account_id == accounts.c.id)
            .where(
                sign_in_methods.c.issuer == issuer, sign_in_methods.c.subject == identity.subject
            )
        )
    ).first()
    if row is None:
        await _write_event(session, occasion, SIGN_IN_FAILED, None)
        return OidcNotSignedIn("unknown_subject")
    if row.status != ACTIVE:
        await _write_event(session, occasion, SIGN_IN_FAILED, row.id)
        return OidcNotSignedIn("account_unavailable")
    if opening.previous_token is not None:
        await end_session(session, opening.previous_token)
    started = await start_session(
        session,
        account_id=row.id,
        now=occasion.now,
        lifetimes=opening.lifetimes,
        bearer_client=opening.bearer_client,
    )
    await _write_event(session, occasion, SIGN_IN_SUCCEEDED, row.id)
    return OidcSignedIn(account_id=row.id, started=started)


async def record_oidc_reauthentication(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    issuer: str,
    identity: Identity,
    occasion: Occasion,
) -> Reauthenticated | ReauthenticationRefused:
    """Set `reauthenticated_at` of the session the exchange started from, when the provider
    returned the subject of one of that account's sign-in methods; refuse another subject.

    One statement checks the session is usable and the subject is the account's, so a return for
    another subject changes nothing (ADR-0070).
    """
    owner = await session.scalar(select(sessions.c.account_id).where(sessions.c.id == session_id))
    proven = await session.scalar(
        update(sessions)
        .where(
            sessions.c.id == session_id,
            sessions.c.revoked_at.is_(None),
            sessions.c.expires_at > occasion.now,
            select(sign_in_methods.c.id)
            .where(
                sign_in_methods.c.account_id == sessions.c.account_id,
                sign_in_methods.c.issuer == issuer,
                sign_in_methods.c.subject == identity.subject,
            )
            .exists(),
        )
        .values(reauthenticated_at=occasion.now)
        .returning(sessions.c.id)
    )
    if proven is None:
        await _write_event(session, occasion, REAUTHENTICATION_FAILED, owner)
        return ReauthenticationRefused()
    await _write_event(session, occasion, REAUTHENTICATED, owner)
    return Reauthenticated(at=occasion.now)


@dataclass(frozen=True)
class OidcLinked:
    account_id: uuid.UUID


@dataclass(frozen=True)
class OidcNotLinked:
    """Nothing was linked. `session`: the session is gone or unusable; `not_recent`: its proof of
    identity is too old; `already_linked`: some account (this one or another) already holds the
    sign-in method `(issuer, subject)`."""

    reason: Literal["session", "not_recent", "already_linked"]


async def record_oidc_link(  # noqa: PLR0913 - the parts of one return, each needed
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    issuer: str,
    identity: Identity,
    occasion: Occasion,
    max_age: dt.timedelta,
) -> OidcLinked | OidcNotLinked:
    """Attach the sign-in method `(issuer, subject)` to the account of the session the exchange
    started from, when that session is usable and its proof of identity is recent (ADR-0070).

    Both sides are proven: the session's recent re-authentication, and the sign-in at the new
    provider the caller has checked. A method some account already holds is refused, whichever
    account that is: it is never moved. The address `identity` announces is not read.
    """
    owner = (
        await session.execute(
            select(sessions.c.account_id, sessions.c.reauthenticated_at, accounts.c.status)
            .join(accounts, accounts.c.id == sessions.c.account_id)
            .where(
                sessions.c.id == session_id,
                sessions.c.revoked_at.is_(None),
                sessions.c.expires_at > occasion.now,
            )
        )
    ).first()
    if owner is None or owner.status != ACTIVE:
        await _write_event(session, occasion, SIGN_IN_METHOD_LINK_FAILED, None)
        return OidcNotLinked("session")
    if not is_recent(occasion.now, owner.reauthenticated_at, max_age):
        await _write_event(session, occasion, SIGN_IN_METHOD_LINK_FAILED, owner.account_id)
        return OidcNotLinked("not_recent")
    # The unique constraint on `(issuer, subject)` decides, in one statement.
    linked = await session.scalar(
        postgresql_insert(sign_in_methods)
        .values(
            id=uuid.uuid7(),
            account_id=owner.account_id,
            issuer=issuer,
            subject=identity.subject,
        )
        .on_conflict_do_nothing()
        .returning(sign_in_methods.c.id)
    )
    if linked is None:
        await _write_event(session, occasion, SIGN_IN_METHOD_LINK_FAILED, owner.account_id)
        return OidcNotLinked("already_linked")
    await _write_event(session, occasion, SIGN_IN_METHOD_LINKED, owner.account_id)
    return OidcLinked(account_id=owner.account_id)
