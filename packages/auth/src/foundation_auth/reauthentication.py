"""Recent re-authentication before a sensitive change (ADR-0070, point 1): its proof, and the password.

A session records the instant of its last proof of identity in `sessions.reauthenticated_at`: a
sign-in sets it, and so does a re-authentication. A sensitive change is allowed only
while that instant is less than the configured age old (`sessions.is_recent`).

The services receive the session of the caller's transaction and never commit (ADR-0072). Like
sign-in, re-authentication takes two units of work with the hash between them (ADR-0009):
`find_session_with_password` reads, the caller verifies the password with no transaction open,
then `record_reauthentication` or `record_reauthentication_failed` writes. No password hashing
runs here.

An account with no password signs in again at its provider (`oidc_store.py`) or gives a code sent to
its address (`reauthentication_code.py`).
"""

import datetime as dt
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.activity import activity_is_due, record_activity
from foundation_auth.sessions import (
    COOKIE_TRANSPORT,
    SessionActive,
    SessionLifetimes,
    Transport,
    session_state,
)
from foundation_auth.sign_in import LOCAL_METHOD_DETAILS, Occasion
from foundation_auth.sign_up import ACCOUNT_ACTOR, ACCOUNT_TARGET, ACTIVE, LOCAL_ISSUER
from foundation_auth.tables import accounts, auth_events, credentials, sessions, sign_in_methods
from foundation_auth.tokens import hash_token

REAUTHENTICATED: Final = "auth.reauthenticated"
REAUTHENTICATION_FAILED: Final = "auth.reauthentication_failed"


@dataclass(frozen=True)
class CurrentSession:
    """The session of a request that may be used, and the proof of identity it records."""

    session_id: uuid.UUID
    account_id: uuid.UUID
    reauthenticated_at: dt.datetime | None


async def find_current_session(
    session: AsyncSession,
    token_value: str | None,
    now: dt.datetime,
    lifetimes: SessionLifetimes,
    *,
    transport: Transport = COOKIE_TRANSPORT,
) -> CurrentSession | None:
    """The session a token stands for, or `None` for no token, an unknown or malformed one, one
    sent on the other transport (ADR-0107), a session past either of its expiries and one whose
    account may not sign in.

    A caller that reads the `Authorization` header says so with `transport`; without it, only a
    cookie session is found.

    `last_seen_at` is updated when it is due, by one statement that cannot move it backward.
    """
    if token_value is None:
        return None
    token_hash = hash_token(token_value)
    if token_hash is None:
        return None
    row = (
        await session.execute(
            select(
                sessions.c.id,
                sessions.c.account_id,
                sessions.c.expires_at,
                sessions.c.last_seen_at,
                sessions.c.reauthenticated_at,
                accounts.c.last_active_at,
            )
            .join(accounts, accounts.c.id == sessions.c.account_id)
            .where(
                sessions.c.token_hash == token_hash,
                sessions.c.transport == transport,
                sessions.c.revoked_at.is_(None),
                accounts.c.status == ACTIVE,
            )
        )
    ).first()
    if row is None:
        return None
    state = session_state(
        lifetimes, now=now, expires_at=row.expires_at, last_seen_at=row.last_seen_at
    )
    if not isinstance(state, SessionActive):
        return None
    if activity_is_due(now, row.last_active_at):
        # At most once a day: the use of a session keeps the account from being called inactive.
        # Before the session row is written, the order the account's blocking takes them in.
        await record_activity(session, row.account_id, now)
    if state.touch:
        await session.execute(
            update(sessions)
            .where(sessions.c.id == row.id, sessions.c.last_seen_at < now)
            .values(last_seen_at=now)
        )
    return CurrentSession(
        session_id=row.id, account_id=row.account_id, reauthenticated_at=row.reauthenticated_at
    )


@dataclass(frozen=True)
class SessionPassword:
    """The session of a request with the password of its account, as stored; never logged."""

    current: CurrentSession
    password_hash: str = field(repr=False)


async def find_password_hash(session: AsyncSession, account_id: uuid.UUID) -> str | None:
    """The stored hash of the account's password, or `None` when it has no password."""
    password_hash: str | None = await session.scalar(
        select(credentials.c.password_hash)
        .join(sign_in_methods, sign_in_methods.c.id == credentials.c.sign_in_method_id)
        .where(
            sign_in_methods.c.account_id == account_id,
            sign_in_methods.c.issuer == LOCAL_ISSUER,
        )
    )
    return password_hash


async def find_session_with_password(
    session: AsyncSession,
    token_value: str | None,
    now: dt.datetime,
    lifetimes: SessionLifetimes,
    *,
    transport: Transport = COOKIE_TRANSPORT,
) -> CurrentSession | SessionPassword | None:
    """The session of the request, with its account's password when it has one.

    `None` is no usable session. A `CurrentSession` is a usable session whose account has no
    password, which the caller treats like a wrong password.
    """
    current = await find_current_session(session, token_value, now, lifetimes, transport=transport)
    if current is None:
        return None
    password_hash = await find_password_hash(session, current.account_id)
    if password_hash is None:
        return current
    return SessionPassword(current=current, password_hash=password_hash)


@dataclass(frozen=True)
class Reauthenticated:
    """The proof was right: the session now records `at` as its last proof of identity."""

    at: dt.datetime


@dataclass(frozen=True)
class ReauthenticationRefused:
    """The proof was wrong: the password (or the account has none), or the code."""


ReauthenticationOutcome = Reauthenticated | ReauthenticationRefused


async def _write_event(
    session: AsyncSession,
    occasion: Occasion,
    action: str,
    account_id: uuid.UUID,
    details: Mapping[str, str],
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
            details=details,
            request_id=occasion.request_id,
        )
    )


# `details` names the method. Its default is what an application written before the other methods
# existed records: the password.
async def record_reauthentication(
    session: AsyncSession,
    current: CurrentSession,
    occasion: Occasion,
    details: Mapping[str, str] = LOCAL_METHOD_DETAILS,
) -> Reauthenticated:
    """Write the proof: the session's `reauthenticated_at`, and the log line."""
    await session.execute(
        update(sessions)
        .where(sessions.c.id == current.session_id)
        .values(reauthenticated_at=occasion.now)
    )
    await _write_event(session, occasion, REAUTHENTICATED, current.account_id, details)
    return Reauthenticated(at=occasion.now)


async def record_reauthentication_failed(
    session: AsyncSession,
    current: CurrentSession,
    occasion: Occasion,
    details: Mapping[str, str] = LOCAL_METHOD_DETAILS,
) -> ReauthenticationRefused:
    """Write the log line of a refused re-authentication; the session keeps its last proof."""
    await _write_event(session, occasion, REAUTHENTICATION_FAILED, current.account_id, details)
    return ReauthenticationRefused()
